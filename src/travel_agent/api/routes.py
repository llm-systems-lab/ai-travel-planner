"""Travel planning REST API routes."""

import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Path,
    Query,
    Response,
    status,
)
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from travel_agent.api.auth import require_access_token
from travel_agent.api.concurrency import (
    PLANNING_BUSY_DETAIL,
    acquire_workflow,
    release_workflow,
)
from travel_agent.api.rate_limit import RATE_LIMIT_DETAIL, check_generation_limit
from travel_agent.api.streaming import stream_progress
from travel_agent.db.dependencies import (
    TRIP_HISTORY_UNAVAILABLE_DETAIL,
    get_trip_repository,
)
from travel_agent.db.models import Trip
from travel_agent.db.repository import TripRepository
from travel_agent.graph import graph as compiled_graph
from travel_agent.graph.nodes import reselect_hotel
from travel_agent.integrations.geoapify import (
    MAX_AUTOCOMPLETE_LIMIT,
    MIN_AUTOCOMPLETE_LIMIT,
    GeoapifyClient,
    GeoapifyError,
)
from travel_agent.places import (
    city_suggestions_from_response,
    place_details_from_response,
)
from travel_agent.schemas import (
    STORED_PLAN_CONTEXT,
    CitySuggestion,
    HotelSelectionRequest,
    PlaceDetails,
    TravelPlan,
    TravelRequest,
    TripRecord,
    TripSummary,
)
from travel_agent.state import create_initial_state
from travel_agent.tracing import run_config

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1",
    tags=["trips"],
    dependencies=[Depends(require_access_token)],
)

PLANNING_FAILED_DETAIL = "Travel planning failed. Please try again later."
PLACE_DETAILS_FAILED_DETAIL = "Place details are unavailable. Please try again later."
PLACE_ID_MAX_LENGTH = 256
TRIP_NOT_FOUND_DETAIL = "Trip not found."
HOTEL_NOT_FOUND_DETAIL = "Hotel not found in this trip."

CITY_SUGGESTIONS_FAILED_DETAIL = (
    "City suggestions are unavailable. Please try again later."
)
CITY_QUERY_MIN_LENGTH = 2
CITY_QUERY_MAX_LENGTH = 256

# The client identifies itself with an opaque UUID; used to scope persistence.
ClientId = Annotated[
    UUID, Header(alias="X-Client-ID", description="Opaque client identifier (UUID).")
]


def get_graph() -> Any:
    """Return the compiled Travel Planner LangGraph workflow.

    Exposed as a FastAPI dependency so tests can override it with a fake graph
    without touching the real one.
    """
    return compiled_graph


async def get_geoapify_client() -> AsyncIterator[GeoapifyClient]:
    """Yield a Geoapify client for a single request and close it afterwards.

    Exposed as a dependency so tests can inject a fake without a real API key or
    network access.
    """
    try:
        client = GeoapifyClient()
    except GeoapifyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=PLACE_DETAILS_FAILED_DETAIL,
        ) from None
    try:
        yield client
    finally:
        await client.aclose()


def _require_repository(repository: TripRepository | None) -> TripRepository:
    """Return the repository or fail with ``503`` when persistence is off."""
    if repository is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=TRIP_HISTORY_UNAVAILABLE_DETAIL,
        )
    return repository


def _enforce_generation_limit(client_id: UUID) -> None:
    """Record a generation attempt and raise ``429`` once the quota is spent.

    Shared by the REST and SSE endpoints so both draw on the same per-client
    rolling window. Callers invoke it exactly once per request, after the
    workflow slot is acquired and immediately before the workflow starts, so a
    busy ``503`` never consumes quota while a failed generation still counts.
    """
    decision = check_generation_limit(client_id)
    if not decision.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=RATE_LIMIT_DETAIL,
            headers={"Retry-After": str(decision.retry_after)},
        )


def _destination_coordinates(
    plan_data: dict[str, Any],
) -> tuple[float | None, float | None]:
    """Best-effort destination centre for a map preview.

    Prefers the forecast/geocoding coordinates, then the first verified place.
    Returns ``(None, None)`` when nothing reliable is available (no fabrication).
    """
    weather = plan_data.get("weather")
    if isinstance(weather, dict):
        latitude = weather.get("latitude")
        longitude = weather.get("longitude")
        if isinstance(latitude, (int, float)) and isinstance(longitude, (int, float)):
            return float(latitude), float(longitude)

    places = plan_data.get("places")
    if isinstance(places, list):
        for place in places:
            if not isinstance(place, dict) or not place.get("coordinates_verified"):
                continue
            latitude = place.get("latitude")
            longitude = place.get("longitude")
            if isinstance(latitude, (int, float)) and isinstance(
                longitude, (int, float)
            ):
                return float(latitude), float(longitude)
    return None, None


def _trip_summary(trip: Trip, plan_data: dict[str, Any]) -> TripSummary:
    request = plan_data.get("request")
    request = request if isinstance(request, dict) else {}
    latitude, longitude = _destination_coordinates(plan_data)
    return TripSummary(
        id=trip.id,
        origin=trip.origin,
        destination=trip.destination,
        departure_date=trip.departure_date,
        return_date=trip.return_date,
        created_at=trip.created_at,
        adults=int(request.get("adults", 1)),
        children_ages=[int(age) for age in request.get("children_ages") or []],
        estimated_total_cost=plan_data.get("estimated_total_cost"),
        currency=str(plan_data.get("currency") or "EUR"),
        destination_latitude=latitude,
        destination_longitude=longitude,
    )


def _trip_record(trip: Trip) -> TripRecord:
    return TripRecord(
        **_trip_summary(trip, trip.plan).model_dump(),
        plan=TravelPlan.model_validate(trip.plan, context=STORED_PLAN_CONTEXT),
    )


def _unsaved_record(plan: TravelPlan) -> TripRecord:
    """Record for a plan that was not persisted (no database configured).

    Mirrors a stored trip with ``id=None`` so the caller still receives the plan
    and its summary without a database write.
    """
    request = plan.request
    latitude, longitude = _destination_coordinates(plan.model_dump(mode="json"))
    return TripRecord(
        id=None,
        origin=request.origin,
        destination=request.destination,
        departure_date=request.departure_date,
        return_date=request.return_date,
        created_at=datetime.now(UTC),
        adults=request.adults,
        children_ages=list(request.children_ages),
        estimated_total_cost=plan.estimated_total_cost,
        currency=plan.currency,
        destination_latitude=latitude,
        destination_longitude=longitude,
        plan=plan,
    )


async def _persist_trip(
    repository: TripRepository | None,
    client_id: UUID,
    plan: TravelPlan,
) -> Trip | None:
    """Store the generated plan when persistence is configured.

    Best-effort by design: a storage failure is logged but never fails an
    otherwise successful plan. Returns the stored trip, or ``None`` when
    persistence is disabled or the write failed. Called at most once per
    successful generation, so exactly one row is written.
    """
    if repository is None:
        return None
    try:
        return await repository.create(
            client_id=client_id,
            origin=plan.request.origin,
            destination=plan.request.destination,
            departure_date=plan.request.departure_date,
            return_date=plan.request.return_date,
            plan=plan.model_dump(mode="json"),
        )
    except SQLAlchemyError:
        logger.exception("Failed to persist the generated trip.")
        return None


@router.post("/trips", response_model=TripRecord)
async def create_trip(
    request: TravelRequest,
    workflow: Annotated[Any, Depends(get_graph)],
    client_id: ClientId,
    repository: Annotated[TripRepository | None, Depends(get_trip_repository)],
) -> TripRecord:
    """Plan a trip and return the saved trip record (``id`` + ``plan``).

    Runs the existing LangGraph workflow asynchronously. The workflow itself
    delivers the plan via Telegram when appropriate, so this endpoint never
    sends a notification on its own. Provider and planning failures are reported
    as a generic ``502`` without exposing internal details. On success the plan
    is stored once for the client (``X-Client-ID``) when persistence is
    configured, and the stored record is returned; when persistence is disabled
    the record carries ``id: null``.

    At most one workflow runs at a time (shared with the SSE endpoint); when the
    single slot is already taken the request fails fast with ``503`` instead of
    queueing. The slot is held only for the workflow itself, never while the plan
    is persisted.

    Each client (``X-Client-ID``) may start at most five generations per rolling
    hour, shared with the SSE endpoint. The attempt is recorded once the workflow
    slot is acquired (a busy ``503`` does not consume quota); a sixth attempt
    fails with ``429`` and a ``Retry-After`` header before the workflow starts.
    """
    config = run_config()
    if not await acquire_workflow():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=PLANNING_BUSY_DETAIL,
        )
    try:
        _enforce_generation_limit(client_id)
        result = await workflow.ainvoke(create_initial_state(request), config)
    except HTTPException:
        raise
    except Exception:
        logger.exception("Travel planning workflow raised an unexpected error.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=PLANNING_FAILED_DETAIL,
        ) from None
    finally:
        release_workflow()

    plan = result.get("final_plan") if isinstance(result, dict) else None
    if not isinstance(plan, TravelPlan):
        logger.warning(
            "Travel planning produced no usable plan (status=%s).",
            result.get("status") if isinstance(result, dict) else "unknown",
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=PLANNING_FAILED_DETAIL,
        ) from None

    trip = await _persist_trip(repository, client_id, plan)
    if trip is None:
        return _unsaved_record(plan)
    return _trip_record(trip)


@router.get("/trips", response_model=list[TripSummary])
async def list_trips(
    client_id: ClientId,
    repository: Annotated[TripRepository | None, Depends(get_trip_repository)],
) -> list[TripSummary]:
    """List the client's saved trips, newest first."""
    trips = await _require_repository(repository).list_for_client(client_id)
    return [_trip_summary(trip, trip.plan) for trip in trips]


@router.get("/trips/{trip_id}", response_model=TripRecord)
async def get_trip(
    trip_id: UUID,
    client_id: ClientId,
    repository: Annotated[TripRepository | None, Depends(get_trip_repository)],
) -> TripRecord:
    """Return one saved trip with its full plan, scoped to the client."""
    trip = await _require_repository(repository).get_for_client(trip_id, client_id)
    if trip is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=TRIP_NOT_FOUND_DETAIL,
        )
    return _trip_record(trip)


@router.post("/trips/{trip_id}/hotel", response_model=TripRecord)
async def select_trip_hotel(
    trip_id: UUID,
    selection: HotelSelectionRequest,
    client_id: ClientId,
    repository: Annotated[TripRepository | None, Depends(get_trip_repository)],
) -> TripRecord:
    """Select a saved hotel for an existing trip by its stable id.

    Scoped to ``X-Client-ID``: the trip must belong to the client and the hotel
    id must exist in its saved ``hotel_options`` (both ``404`` otherwise). The
    plan's ``selected_hotel``, ``hotel_options`` order, ``hotel_categories``,
    ``estimated_total_cost`` and budget-overrun note are updated and persisted.
    No workflow is run and no provider is contacted.
    """
    repository = _require_repository(repository)
    trip = await repository.get_for_client(trip_id, client_id)
    if trip is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=TRIP_NOT_FOUND_DETAIL,
        )

    plan = reselect_hotel(
        TravelPlan.model_validate(trip.plan, context=STORED_PLAN_CONTEXT),
        selection.hotel_id,
    )
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=HOTEL_NOT_FOUND_DETAIL,
        )

    updated = await repository.update_plan_for_client(
        trip_id, client_id, plan.model_dump(mode="json")
    )
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=TRIP_NOT_FOUND_DETAIL,
        )
    return _trip_record(updated)


@router.delete("/trips/{trip_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_trip(
    trip_id: UUID,
    client_id: ClientId,
    repository: Annotated[TripRepository | None, Depends(get_trip_repository)],
) -> Response:
    """Delete one saved trip, scoped to the client."""
    deleted = await _require_repository(repository).delete_for_client(
        trip_id, client_id
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=TRIP_NOT_FOUND_DETAIL,
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/trips/stream")
async def stream_trip(
    request: TravelRequest,
    workflow: Annotated[Any, Depends(get_graph)],
    client_id: ClientId,
    repository: Annotated[TripRepository | None, Depends(get_trip_repository)],
) -> StreamingResponse:
    """Stream trip planning progress as Server-Sent Events.

    Accepts the same body as ``POST /api/v1/trips`` and runs the identical
    workflow once, emitting ``progress`` events from real LangGraph node
    lifecycle events, then a ``completed`` event carrying the flat ``TravelPlan``
    plus the persisted ``trip_id`` (or an ``error`` event on failure). On success
    the plan is stored once for the client (``X-Client-ID``) when persistence is
    configured; the ``completed`` event exposes the stored trip's id.

    Shares the per-client generation quota with ``POST /api/v1/trips``. The
    attempt is recorded once the workflow slot is acquired (a busy ``503`` does
    not consume quota); a sixth attempt fails with ``429`` and a ``Retry-After``
    header before any streaming begins.
    """
    state = create_initial_state(request)
    config = run_config()

    async def _persist_completed(plan: TravelPlan) -> UUID | None:
        trip = await _persist_trip(repository, client_id, plan)
        return trip.id if trip is not None else None

    # Reserve the single workflow slot up front so a busy server can answer with
    # ``503`` before any streaming begins; the stream releases it when it ends,
    # fails, or is cancelled by a client disconnect.
    if not await acquire_workflow():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=PLANNING_BUSY_DETAIL,
        )
    try:
        _enforce_generation_limit(client_id)
    except HTTPException:
        release_workflow()
        raise

    return StreamingResponse(
        stream_progress(
            workflow,
            state,
            config,
            on_completed=_persist_completed,
            on_release=release_workflow,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.get(
    "/places/cities",
    response_model=list[CitySuggestion],
    tags=["places"],
)
async def search_cities(
    text: Annotated[
        str,
        Query(
            description="City or town name to autocomplete.",
            max_length=CITY_QUERY_MAX_LENGTH,
        ),
    ],
    client: Annotated[GeoapifyClient, Depends(get_geoapify_client)],
    limit: Annotated[
        int, Query(ge=MIN_AUTOCOMPLETE_LIMIT, le=MAX_AUTOCOMPLETE_LIMIT)
    ] = MAX_AUTOCOMPLETE_LIMIT,
) -> list[CitySuggestion]:
    """Autocomplete city and town names for the frontend location inputs.

    Read-only: returns only the fields the frontend needs (name, country,
    country_code, latitude, longitude). Queries shorter than
    ``CITY_QUERY_MIN_LENGTH`` characters return an empty list without contacting
    the provider; an empty provider result also yields an empty list. A provider
    failure yields a generic ``502`` without exposing internal details, and the
    Geoapify API key never leaves the backend.
    """
    query = text.strip()
    if len(query) < CITY_QUERY_MIN_LENGTH:
        return []

    try:
        data = await client.autocomplete_cities(query, limit)
    except GeoapifyError:
        logger.warning("Geoapify city autocomplete lookup failed.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=CITY_SUGGESTIONS_FAILED_DETAIL,
        ) from None

    return city_suggestions_from_response(data, query)


@router.get(
    "/places/{place_id}",
    response_model=PlaceDetails,
    response_model_exclude_none=True,
    tags=["places"],
)
async def get_place_details(
    place_id: Annotated[str, Path(min_length=1, max_length=PLACE_ID_MAX_LENGTH)],
    client: Annotated[GeoapifyClient, Depends(get_geoapify_client)],
) -> PlaceDetails:
    """Return on-demand Geoapify details for a single place id.

    Read-only: only the fields Geoapify actually returned are included, and every
    other field is omitted from the response. A response with no usable feature
    yields ``404``; a provider failure yields a generic ``502`` without exposing
    internal details.
    """
    try:
        data = await client.place_details(place_id)
    except GeoapifyError:
        logger.warning("Geoapify place details lookup failed.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=PLACE_DETAILS_FAILED_DETAIL,
        ) from None

    details = place_details_from_response(data, place_id)
    if details is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Place details were not found.",
        )
    return details
