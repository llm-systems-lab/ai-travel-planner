"""Orchestration nodes for the Travel Planner graph.

``transport_agent`` and ``destination_agent`` run in parallel; ``itinerary_agent``
then turns their research into a day-by-day plan, ``finalize_plan`` assembles the
:class:`~travel_agent.schemas.TravelPlan`, and ``notify_user`` delivers it through
the Travel Notification MCP server.
"""

import asyncio
import html
import json
import logging
import os
import re
from decimal import Decimal
from pathlib import Path
from typing import Any, TypeGuard

from mcp import StdioServerParameters

from travel_agent.agents.destination import (
    DestinationResponse,
    create_destination_agent,
)
from travel_agent.agents.itinerary import ItineraryResponse, create_itinerary_agent
from travel_agent.agents.transport import TransportResponse, create_transport_agent
from travel_agent.hotels import hotels_from_tool_messages
from travel_agent.hotels import rank_hotels as _rank_hotels
from travel_agent.itinerary import finalize_itinerary, validate_itinerary
from travel_agent.mcp_client import MCPClient
from travel_agent.schemas import (
    HotelOption,
    ItineraryActivity,
    ItineraryDay,
    Place,
    TravelPlan,
    TravelRequest,
    WeatherForecast,
)
from travel_agent.state import TravelState

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[3]

NOTIFICATION_SERVER_MODULE = "travel_agent.mcp_servers.travel_notification.server"

MAX_PLACES_IN_PROMPT = 15
MAX_ITINERARY_ATTEMPTS = 3
MAX_ITINERARY_CORRECTIONS = 2
MAX_RETRY_DELAY_SECONDS = 60.0
_RETRY_DELAY_PATTERN = re.compile(
    r"retry[^0-9]*([0-9]+(?:\.[0-9]+)?)\s*s", re.IGNORECASE
)


def _transport_prompt(request: TravelRequest) -> str:
    return (
        "Research transport for this trip.\n\n"
        f"Travel request:\n{request.model_dump_json(indent=2)}\n\n"
        "Find flight options for the exact origin, destination and dates, and "
        "hotel options for the destination and stay dates. Use only the "
        "available tools and report only what they return."
    )


def _destination_prompt(request: TravelRequest) -> str:
    interests = ", ".join(request.interests) if request.interests else "none specified"
    return (
        "Research the destination for this trip.\n\n"
        f"Travel request:\n{request.model_dump_json(indent=2)}\n\n"
        f"The traveller's interests are: {interests}. Use them to decide which "
        "attractions, museums, historic buildings, landmarks and restaurants to "
        "search for, and to select the most relevant places.\n\n"
        "Resolve the destination coordinates, then find attractions and "
        "restaurants and retrieve the weather forecast for the travel dates. "
        "Use only the available tools and report only what they return."
    )


def _request_summary(request: TravelRequest) -> dict[str, Any]:
    """Return only the request fields the itinerary agent needs."""
    return {
        "destination": request.destination,
        "departure_date": request.departure_date.isoformat(),
        "return_date": request.return_date.isoformat(),
        "adults": request.adults,
        "children_ages": request.children_ages,
        "interests": request.interests,
        "travel_pace": request.travel_pace,
        "total_budget": (
            str(request.total_budget) if request.total_budget is not None else None
        ),
        "currency": request.currency,
        "hotel_preferences": request.hotel_preferences,
        "additional_notes": request.additional_notes,
    }


def _hotel_summary(hotel: HotelOption) -> dict[str, Any]:
    """Return only the hotel fields useful for itinerary planning."""
    return {
        "name": hotel.name,
        "latitude": hotel.latitude,
        "longitude": hotel.longitude,
    }


def _place_summary(place: Place) -> dict[str, Any]:
    """Return only the place fields useful for itinerary planning."""
    return {
        "name": place.name,
        "category": place.category,
        "latitude": place.latitude,
        "longitude": place.longitude,
        "description": place.description,
        "rating": place.rating,
    }


def _weather_summary(
    weather: WeatherForecast, request: TravelRequest
) -> dict[str, Any] | None:
    """Return the forecast days that fall within the trip, or None."""
    days = [
        {
            "date": day.date.isoformat(),
            "weather_code": day.weather_code,
            "temperature_max": day.temperature_max,
            "temperature_min": day.temperature_min,
            "precipitation_probability": day.precipitation_probability,
            "precipitation_sum": day.precipitation_sum,
            "wind_speed_max": day.wind_speed_max,
        }
        for day in weather.days
        if request.departure_date <= day.date <= request.return_date
    ]
    if not days:
        return None
    return {"timezone": weather.timezone, "days": days}


_ARTWORK_CATEGORY = "tourism.attraction.artwork"
_ARTWORK_WORDS = (
    "sculpture",
    "memorial",
    "statue",
    "monument",
    "artwork",
    "art installation",
    "fountain",
)


def _interest_terms(interests: list[str]) -> list[str]:
    """Normalize interests into lowercase, non-empty search terms."""
    return [term.strip().lower() for term in interests if term.strip()]


def _matches_interest(place: Place, terms: list[str]) -> bool:
    """Return True when the place text contains any interest term."""
    if not terms:
        return False
    text = f"{place.name} {place.category} {place.description or ''}".lower()
    return any(term in text for term in terms)


def _is_generic_artwork(place: Place) -> bool:
    """Return True for generic artworks, sculptures and memorials."""
    if place.category.lower() == _ARTWORK_CATEGORY:
        return True
    text = f"{place.name} {place.description or ''}".lower()
    return any(word in text for word in _ARTWORK_WORDS)


def _relevance_rank(place: Place, terms: list[str]) -> tuple[int, float]:
    """Rank key: interest matches first, generic artworks last, rating second."""
    if _matches_interest(place, terms):
        tier = 0
    elif _is_generic_artwork(place):
        tier = 2
    else:
        tier = 1
    return tier, -(place.rating or 0.0)


def _select_places(
    places: list[Place], interests: list[str], limit: int = MAX_PLACES_IN_PROMPT
) -> list[Place]:
    """Rank places by interest relevance, then rating, preserving diversity.

    Ranking is always applied, regardless of how many places were returned.
    Interest matches come first, generic artworks and memorials are pushed to
    the end unless they match an interest, and rating breaks ties. One place per
    category is taken first so the result stays varied, then the remaining
    places fill the limit in ranked order.
    """
    if not places:
        return []

    terms = _interest_terms(interests)
    ranked = sorted(places, key=lambda place: _relevance_rank(place, terms))

    selected: list[Place] = []
    chosen: set[int] = set()
    seen_categories: set[str] = set()
    for position, place in enumerate(ranked):
        if len(selected) >= limit:
            return selected
        if _is_generic_artwork(place) and not _matches_interest(place, terms):
            continue
        if place.category in seen_categories:
            continue
        selected.append(place)
        chosen.add(position)
        seen_categories.add(place.category)

    for position, place in enumerate(ranked):
        if len(selected) >= limit:
            break
        if position in chosen:
            continue
        selected.append(place)
    return selected


def _itinerary_prompt(state: TravelState) -> str:
    """Build a compact itinerary prompt without flight options or raw models."""
    request = state["request"]
    payload: dict[str, Any] = {
        "trip": _request_summary(request),
        "hotels": [_hotel_summary(hotel) for hotel in state.get("hotel_options", [])],
        "places": [
            _place_summary(place)
            for place in _select_places(state.get("places", []), request.interests)
        ],
    }

    flights = state.get("flight_options", [])
    if flights:
        payload["flights"] = [
            {
                "airline": option.airline,
                "departure_airport": option.departure_airport,
                "arrival_airport": option.arrival_airport,
                "departure_at": option.departure_at.isoformat(),
                "arrival_at": option.arrival_at.isoformat(),
            }
            for option in flights[:4]
        ]

    weather = state.get("weather")
    if weather is not None:
        weather_payload = _weather_summary(weather, request)
        if weather_payload is not None:
            payload["weather"] = weather_payload

    return (
        "Build a day-by-day itinerary from this research. Give every activity "
        "an explicit start (`time`) and end (`end_time`) in HH:MM.\n\n"
        f"{json.dumps(payload, indent=2)}\n\n"
        "Use the geography tools to evaluate distances and travel times between "
        "consecutive activities. Do not invent any values."
    )


def _correction_prompt(
    state: TravelState, days: list[ItineraryDay], issues: list[str]
) -> str:
    """Ask the agent to fix a validated-but-invalid itinerary."""
    payload = {
        "trip": _request_summary(state["request"]),
        "itinerary": [day.model_dump(mode="json") for day in days],
        "issues": issues,
    }
    return (
        "The itinerary below failed validation. Fix the listed issues and "
        "return a corrected itinerary with one day per trip date and both "
        "start (`time`) and end (`end_time`) times for every activity.\n\n"
        f"{json.dumps(payload, indent=2)}"
    )


def initialize(state: TravelState) -> dict[str, Any]:
    """Validate the request and mark the search phase as started."""
    if state.get("request") is None:
        return {
            "status": "failed",
            "errors": ["No TravelRequest was provided to the workflow."],
        }
    return {"status": "searching"}


async def transport_agent(state: TravelState) -> dict[str, Any]:
    """Run the Transport Agent and store flight and hotel options."""
    request = state.get("request")
    if request is None:
        return {}
    if state.get("flight_options") or state.get("hotel_options"):
        return {}

    try:
        agent = await create_transport_agent()
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": _transport_prompt(request)}]}
        )
    except Exception as exc:
        return {
            "errors": [f"Transport Agent failed: {exc}"],
            "notes": ["Flight and hotel research failed; no transport data available."],
        }

    response = result.get("structured_response")
    if not isinstance(response, TransportResponse):
        return {
            "errors": ["Transport Agent returned no structured result."],
            "notes": ["Flight and hotel research produced no usable data."],
        }

    # Prefer the deterministic hotel records parsed by the MCP server; fall
    # back to the agent's structured output only when none are available.
    deterministic_hotels = hotels_from_tool_messages(result.get("messages", []))

    return {
        "flight_options": response.flight_options,
        "hotel_options": deterministic_hotels or response.hotel_options,
        "notes": response.notes,
    }


async def destination_agent(state: TravelState) -> dict[str, Any]:
    """Run the Destination Agent and store places and the weather forecast."""
    request = state.get("request")
    if request is None:
        return {}
    if state.get("places") or state.get("weather") is not None:
        return {}

    try:
        agent = await create_destination_agent()
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": _destination_prompt(request)}]}
        )
    except Exception as exc:
        return {
            "errors": [f"Destination Agent failed: {exc}"],
            "notes": ["Destination research failed; no places or weather available."],
        }

    response = result.get("structured_response")
    if not isinstance(response, DestinationResponse):
        return {
            "errors": ["Destination Agent returned no structured result."],
            "notes": ["Destination research produced no usable data."],
        }

    return {
        "places": response.places,
        "weather": response.weather,
        "notes": response.notes,
    }


def rank_hotels(state: TravelState) -> dict[str, Any]:
    """Rank hotels after both research agents have finished.

    Uses the destination city centre (the weather forecast coordinates) as the
    primary location reference and the researched places as a secondary signal.
    Performs no API or LLM calls.
    """
    request = state.get("request")
    hotels = state.get("hotel_options", [])
    if request is None or not hotels:
        return {}

    weather = state.get("weather")
    centre = (weather.latitude, weather.longitude) if weather is not None else None

    return {"hotel_options": _rank_hotels(hotels, request, state.get("places"), centre)}


def _has_research(state: TravelState) -> bool:
    return bool(
        state.get("flight_options")
        or state.get("hotel_options")
        or state.get("places")
        or state.get("weather") is not None
    )


def _is_rate_limit_error(exc: Exception) -> bool:
    """Return True for Gemini rate-limit (429 / RESOURCE_EXHAUSTED) errors."""
    if getattr(exc, "code", None) == 429 or getattr(exc, "status_code", None) == 429:
        return True
    text = str(exc).upper()
    return "429" in text or "RESOURCE_EXHAUSTED" in text


def _retry_delay_seconds(exc: Exception, attempt: int) -> float:
    """Respect Gemini's suggested retry delay, else use exponential backoff."""
    delay = getattr(exc, "retry_delay", None)
    if isinstance(delay, (int, float)):
        return min(float(delay), MAX_RETRY_DELAY_SECONDS)
    match = _RETRY_DELAY_PATTERN.search(str(exc))
    if match:
        return min(float(match.group(1)), MAX_RETRY_DELAY_SECONDS)
    return float(2**attempt)


async def _invoke_itinerary_agent(agent: Any, prompt: str) -> Any:
    """Invoke the agent, retrying temporary Gemini rate-limit errors."""
    payload = {"messages": [{"role": "user", "content": prompt}]}
    for attempt in range(1, MAX_ITINERARY_ATTEMPTS + 1):
        try:
            return await agent.ainvoke(payload)
        except Exception as exc:
            if attempt >= MAX_ITINERARY_ATTEMPTS or not _is_rate_limit_error(exc):
                raise
            delay = _retry_delay_seconds(exc, attempt)
            logger.warning(
                "Itinerary Agent hit a Gemini rate limit (attempt %d/%d); "
                "retrying in %.1fs",
                attempt,
                MAX_ITINERARY_ATTEMPTS,
                delay,
            )
            await asyncio.sleep(delay)
    raise RuntimeError("Itinerary Agent retry loop exited unexpectedly.")


def _geography_server_params() -> StdioServerParameters:
    return StdioServerParameters(
        command="uv",
        args=[
            "run",
            "--project",
            str(PROJECT_ROOT),
            "python",
            "-m",
            "travel_agent.mcp_servers.travel_geography.server",
        ],
        env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT / "src")},
    )


def _content_text(result: Any) -> str:
    for item in getattr(result, "content", None) or []:
        text = getattr(item, "text", None)
        if isinstance(text, str):
            return text
    return ""


def _has_coordinates(activity: ItineraryActivity) -> bool:
    """Return True when the activity carries both latitude and longitude."""
    return activity.latitude is not None and activity.longitude is not None


def _normalize_name(name: str) -> str:
    """Normalize a place name for matching: lowercase, collapsed whitespace."""
    return " ".join(name.split()).lower()


def _backfill_activity_coordinates(
    days: list[ItineraryDay], places: list[Place]
) -> tuple[list[ItineraryDay], list[str]]:
    """Populate activity coordinates from matching research places.

    Activities are matched to places by normalized (case-insensitive,
    whitespace-collapsed) name. Existing coordinates are preserved; activities
    that cannot be matched keep empty coordinates and are reported in the notes.
    No coordinates are invented.
    """
    notes: list[str] = []
    by_name: dict[str, Place] = {}
    for place in places:
        by_name.setdefault(_normalize_name(place.name), place)

    updated: list[ItineraryDay] = []
    for day in days:
        activities: list[ItineraryActivity] = []
        for activity in day.activities:
            if _has_coordinates(activity):
                activities.append(activity)
                continue
            match = by_name.get(_normalize_name(activity.name))
            if match is None:
                notes.append(
                    f"No research place matched activity '{activity.name}' on "
                    f"{day.date}; coordinates were left empty."
                )
                activities.append(activity)
                continue
            activities.append(
                activity.model_copy(
                    update={
                        "latitude": match.latitude,
                        "longitude": match.longitude,
                    }
                )
            )
        updated.append(day.model_copy(update={"activities": activities}))
    return updated, notes


_ROUTE_STATUS_PHRASES = (
    "distance matrix",
    "direction tool",
    "directions tool",
    "routing tool",
    "route tool",
)


def _is_route_status_note(note: str) -> bool:
    """Return True for model notes that describe whether routing tools ran.

    Route status is reported deterministically by :func:`_apply_routes`, so
    model-authored claims about the routing tools are dropped rather than
    trusted.
    """
    text = note.lower()
    return any(phrase in text for phrase in _ROUTE_STATUS_PHRASES)


def _parse_matrix(result: Any) -> tuple[list[list[float]], list[list[float]]] | None:
    """Parse an ORS distance-matrix result into ``(distances, durations)``.

    The ORS matrix response exposes ``distances`` (metres) and ``durations``
    (seconds) as square 2D arrays indexed ``[source][destination]``. Missing or
    malformed data yields ``None`` — never an invented value.
    """
    try:
        data = json.loads(_content_text(result))
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    distances = data.get("distances")
    durations = data.get("durations")
    if not _is_square_matrix(distances) or not _is_square_matrix(durations):
        return None
    return distances, durations


def _is_square_matrix(value: Any) -> TypeGuard[list[list[float]]]:
    """Return True for a non-empty square list-of-lists."""
    if not isinstance(value, list) or not value:
        return False
    size = len(value)
    return all(isinstance(row, list) and len(row) == size for row in value)


def _matrix_value(matrix: list[list[float]], source: int, target: int) -> float | None:
    """Return ``matrix[source][target]`` when it is a number, else ``None``."""
    if source < 0 or source >= len(matrix):
        return None
    row = matrix[source]
    if not isinstance(row, list) or target < 0 or target >= len(row):
        return None
    value = row[target]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


async def _fetch_matrix(
    client: MCPClient, coordinates: list[tuple[float, float]]
) -> tuple[list[list[float]], list[list[float]]] | None:
    """Walking distance matrix for ``(latitude, longitude)`` points."""
    result = await client.call_tool(
        "get_distance_matrix",
        {
            "locations": [[longitude, latitude] for latitude, longitude in coordinates],
            "profile": "foot-walking",
        },
    )
    return _parse_matrix(result)


def _route_observability_note(
    processed: int, with_coordinates: int, candidates: int, calculated: int
) -> str:
    """Describe, deterministically, what route calculation actually did."""
    note = (
        f"Route calculation: {processed} itinerary activities processed, "
        f"{with_coordinates} with coordinates, {candidates} consecutive pair(s) "
        f"eligible, {calculated} route(s) calculated."
    )
    if candidates == 0:
        note += (
            " No routes were calculated because no two consecutive activities "
            "on the same day had coordinates."
        )
    elif calculated == 0:
        note += (
            " No routes were calculated because the distance matrix was unavailable."
        )
    return note


async def _apply_routes(
    days: list[ItineraryDay],
) -> tuple[list[ItineraryDay], list[str]]:
    """Fill travel distance/duration for consecutive same-day activities.

    Coordinates are expected to be populated already (see
    :func:`_backfill_activity_coordinates`). One ``get_distance_matrix`` request
    is made per day over that day's activities that have coordinates, and only
    the values for consecutive activities are stored on the arriving activity.
    A single MCP session is opened for the whole operation and closed on exit,
    including when a call fails.
    """
    notes: list[str] = []
    updated = [day.model_copy(deep=True) for day in days]

    processed = sum(len(day.activities) for day in updated)
    with_coordinates = sum(
        1
        for day in updated
        for activity in day.activities
        if _has_coordinates(activity)
    )

    candidates = 0
    calculated = 0

    planned: list[
        tuple[ItineraryDay, list[tuple[int, int, int]], list[tuple[float, float]]]
    ] = []
    for day in updated:
        located: list[tuple[int, float, float]] = []
        for index, activity in enumerate(day.activities):
            if activity.latitude is None or activity.longitude is None:
                continue
            located.append((index, activity.latitude, activity.longitude))

        pairs = [
            (slot - 1, slot, located[slot][0])
            for slot in range(1, len(located))
            if located[slot][0] == located[slot - 1][0] + 1
        ]
        candidates += len(pairs)
        if not pairs:
            continue
        coordinates = [(latitude, longitude) for _, latitude, longitude in located]
        planned.append((day, pairs, coordinates))

    if planned:
        try:
            async with MCPClient(_geography_server_params()) as client:
                for day, pairs, coordinates in planned:
                    try:
                        matrix = await _fetch_matrix(client, coordinates)
                    except Exception as exc:
                        notes.append(
                            f"Distance matrix request failed on {day.date}: {exc}"
                        )
                        continue
                    if matrix is None:
                        notes.append(
                            f"No distance matrix data available on {day.date}."
                        )
                        continue

                    distances, durations = matrix
                    for source, target, arriving in pairs:
                        distance = _matrix_value(distances, source, target)
                        duration = _matrix_value(durations, source, target)
                        if distance is None or duration is None:
                            continue
                        day.activities[arriving] = day.activities[arriving].model_copy(
                            update={
                                "travel_distance_km": distance / 1000.0,
                                "travel_duration_minutes": int(round(duration / 60.0)),
                            }
                        )
                        calculated += 1
        except Exception as exc:
            notes.append(f"Route calculation session failed: {exc}")

    notes.append(
        _route_observability_note(processed, with_coordinates, candidates, calculated)
    )
    return updated, notes


async def itinerary_agent(state: TravelState) -> dict[str, Any]:
    """Run the Itinerary Agent once both research agents have finished."""
    if state.get("itinerary"):
        return {}

    if not _has_research(state):
        return {
            "status": "failed",
            "errors": [
                "Itinerary generation skipped: no research results were available."
            ],
        }

    try:
        agent = await create_itinerary_agent()
        result = await _invoke_itinerary_agent(agent, _itinerary_prompt(state))
    except Exception as exc:
        return {
            "status": "planning",
            "errors": [f"Itinerary Agent failed: {exc}"],
            "notes": ["Itinerary generation failed; the plan has no daily schedule."],
        }

    response = result.get("structured_response")
    if not isinstance(response, ItineraryResponse):
        return {
            "status": "planning",
            "errors": ["Itinerary Agent returned no structured result."],
            "notes": ["Itinerary generation produced no usable schedule."],
        }

    days, notes, issues = validate_itinerary(
        response.days, state["request"], state.get("flight_options")
    )
    notes = [*response.notes, *notes]

    attempts = 0
    while issues and attempts < MAX_ITINERARY_CORRECTIONS:
        attempts += 1
        try:
            result = await _invoke_itinerary_agent(
                agent, _correction_prompt(state, days, issues)
            )
        except Exception as exc:
            notes.append(f"Itinerary correction attempt failed: {exc}")
            break
        corrected = result.get("structured_response")
        if not isinstance(corrected, ItineraryResponse):
            notes.append("Itinerary correction returned no structured result.")
            break
        days, more_notes, issues = validate_itinerary(
            corrected.days, state["request"], state.get("flight_options")
        )
        notes.extend(more_notes)

    if issues:
        notes.extend(f"Unresolved itinerary issue: {issue}" for issue in issues)

    days, fallback_notes = finalize_itinerary(
        days, state["request"], state.get("flight_options")
    )
    notes.extend(fallback_notes)

    # Route status is reported deterministically below, so drop any model note
    # claiming whether the routing tools ran.
    notes = [note for note in notes if not _is_route_status_note(note)]

    days, coordinate_notes = _backfill_activity_coordinates(
        days, state.get("places", [])
    )
    notes.extend(coordinate_notes)

    days, route_notes = await _apply_routes(days)
    notes.extend(route_notes)

    return {
        "status": "planning",
        "itinerary": days,
        "notes": notes,
    }


def _estimate_total_cost(state: TravelState) -> Decimal | None:
    """Cheapest flight plus cheapest hotel total, only in one known currency."""
    currency = state["request"].currency
    flights = state.get("flight_options", [])
    hotels = state.get("hotel_options", [])

    if any(option.currency != currency for option in flights):
        return None

    hotel_totals = [
        hotel.price_total
        for hotel in hotels
        if hotel.currency == currency and hotel.price_total is not None
    ]
    if len(hotel_totals) != len(hotels):
        return None

    if not flights or not hotel_totals:
        return None

    return min(option.price for option in flights) + min(hotel_totals)


def _missing_data_notes(state: TravelState) -> list[str]:
    notes: list[str] = []
    if not state.get("flight_options"):
        notes.append("No flight options are available for this plan.")
    if not state.get("hotel_options"):
        notes.append("No hotel options are available for this plan.")
    if not state.get("places"):
        notes.append("No attractions or restaurants are available for this plan.")
    if state.get("weather") is None:
        notes.append("No weather forecast is available for this plan.")
    if not state.get("itinerary"):
        notes.append("No day-by-day itinerary could be generated.")
    return notes


def build_travel_plan(state: TravelState) -> TravelPlan:
    """Assemble a TravelPlan from the current state without inventing data."""
    request = state["request"]
    cost = _estimate_total_cost(state)
    notes = [*state.get("notes", []), *_missing_data_notes(state)]
    if cost is None:
        notes.append(
            "Estimated total cost is unavailable: it requires at least one "
            "flight and one hotel priced in the requested currency."
        )
    return TravelPlan(
        request=request,
        flight_options=list(state.get("flight_options", [])),
        hotel_options=list(state.get("hotel_options", [])),
        weather=state.get("weather"),
        places=list(state.get("places", [])),
        itinerary=list(state.get("itinerary", [])),
        estimated_total_cost=cost,
        currency=request.currency,
        notes=notes,
    )


def _is_usable(state: TravelState) -> bool:
    return bool(state.get("itinerary")) or _has_research(state)


def finalize_plan(state: TravelState) -> dict[str, Any]:
    """Validate and assemble the final TravelPlan."""
    if not _is_usable(state):
        return {
            "status": "failed",
            "final_plan": None,
            "errors": ["The workflow could not produce a usable travel plan."],
        }
    return {"final_plan": build_travel_plan(state)}


def _escape(text: str) -> str:
    """Escape text for Telegram's HTML parse mode."""
    return html.escape(text, quote=False)


def _hotel_line(hotel: HotelOption) -> str:
    """Render one hotel, linking to its website or booking page when known."""
    name = _escape(hotel.name)
    price = (
        f"{hotel.price_total} {hotel.currency}"
        if hotel.price_total is not None
        else "price unavailable"
    )
    url = hotel.website_url or hotel.booking_url
    if url:
        href = html.escape(url, quote=True)
        return f'- <a href="{href}">{name}</a> ({price})'
    return f"- {name} ({price})"


def _format_plan(plan: TravelPlan) -> str:
    request = plan.request
    lines = [
        f"Travel plan: {_escape(request.origin)} -> {_escape(request.destination)}",
        f"Dates: {request.departure_date} to {request.return_date}",
        f"Travellers: {request.adults} adult(s)",
        "",
    ]

    if plan.flight_options:
        lines.append("Flights:")
        for option in plan.flight_options:
            number = option.flight_number or ""
            lines.append(
                f"- {_escape(option.airline)} {_escape(number)} "
                f"{_escape(option.departure_airport)} -> "
                f"{_escape(option.arrival_airport)} "
                f"({option.price} {option.currency})"
            )

    if plan.hotel_options:
        lines.append("Hotels:")
        lines.extend(_hotel_line(hotel) for hotel in plan.hotel_options)

    if plan.itinerary:
        lines.append("Itinerary:")
        for day in plan.itinerary:
            lines.append(f"- {day.date}: {_escape(day.title)}")
            for activity in day.activities:
                when = f"{_escape(activity.time)} " if activity.time else ""
                lines.append(
                    f"    {when}{_escape(activity.name)} ({_escape(activity.category)})"
                )

    if plan.estimated_total_cost is not None:
        lines.append(
            f"Estimated total cost: {plan.estimated_total_cost} {plan.currency}"
        )

    if plan.notes:
        lines.append("Notes:")
        lines.extend(f"- {_escape(note)}" for note in plan.notes)

    return "\n".join(lines)


def _notification_server_params() -> StdioServerParameters:
    return StdioServerParameters(
        command="uv",
        args=[
            "run",
            "--project",
            str(PROJECT_ROOT),
            "python",
            "-m",
            NOTIFICATION_SERVER_MODULE,
        ],
        env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT / "src")},
    )


async def send_plan_notification(text: str) -> None:
    """Send plan text through the Travel Notification MCP server."""
    async with MCPClient(_notification_server_params()) as client:
        await client.call_tool("send_travel_plan", {"text": text})


async def notify_user(state: TravelState) -> dict[str, Any]:
    """Deliver the completed plan, handling notification failure separately."""
    if state.get("status") == "completed":
        return {}

    plan = state.get("final_plan")
    if plan is None:
        return {
            "status": "failed",
            "errors": ["No travel plan is available to notify."],
        }

    try:
        await send_plan_notification(_format_plan(plan))
    except Exception as exc:
        return {
            "status": "completed",
            "errors": [f"Telegram notification failed: {exc}"],
            "notes": [
                "The travel plan was produced but could not be delivered via Telegram."
            ],
        }

    return {
        "status": "completed",
        "notes": ["The travel plan was sent via Telegram."],
    }
