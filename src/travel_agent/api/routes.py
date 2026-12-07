"""Travel planning REST API routes."""

import logging
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from fastapi.responses import StreamingResponse

from travel_agent.api.auth import require_access_token
from travel_agent.api.streaming import stream_progress
from travel_agent.graph import graph as compiled_graph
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
from travel_agent.schemas import CitySuggestion, PlaceDetails, TravelPlan, TravelRequest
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

CITY_SUGGESTIONS_FAILED_DETAIL = (
    "City suggestions are unavailable. Please try again later."
)
CITY_QUERY_MIN_LENGTH = 2
CITY_QUERY_MAX_LENGTH = 256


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


@router.post("/trips", response_model=TravelPlan)
async def create_trip(
    request: TravelRequest,
    workflow: Annotated[Any, Depends(get_graph)],
) -> TravelPlan:
    """Plan a trip and return the resulting :class:`TravelPlan`.

    Runs the existing LangGraph workflow asynchronously. The workflow itself
    delivers the plan via Telegram when appropriate, so this endpoint never
    sends a notification on its own. Provider and planning failures are reported
    as a generic ``502`` without exposing internal details.
    """
    config = run_config()
    try:
        result = await workflow.ainvoke(create_initial_state(request), config)
    except Exception:
        logger.exception("Travel planning workflow raised an unexpected error.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=PLANNING_FAILED_DETAIL,
        ) from None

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
    return plan


@router.post("/trips/stream")
async def stream_trip(
    request: TravelRequest,
    workflow: Annotated[Any, Depends(get_graph)],
) -> StreamingResponse:
    """Stream trip planning progress as Server-Sent Events.

    Accepts the same body as ``POST /api/v1/trips`` and runs the identical
    workflow once, emitting ``progress`` events from real LangGraph node
    lifecycle events, then a ``completed`` event with the flat ``TravelPlan`` (or
    an ``error`` event on failure). The non-streaming endpoint is unchanged.
    """
    state = create_initial_state(request)
    config = run_config()
    return StreamingResponse(
        stream_progress(workflow, state, config),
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
