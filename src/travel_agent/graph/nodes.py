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
import math
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, TypeGuard

from mcp import StdioServerParameters

from travel_agent.agents.destination import (
    DestinationResponse,
    create_destination_agent,
)
from travel_agent.agents.itinerary import ItineraryResponse, create_itinerary_agent
from travel_agent.agents.prompt_safety import (
    UNTRUSTED_DATA_INTRO,
    untrusted_block,
)
from travel_agent.agents.selection import SelectionChoice, create_selection_agent
from travel_agent.agents.transport import TransportResponse, create_transport_agent
from travel_agent.config import get_settings
from travel_agent.flights import STATUS_NOT_CALLED as FLIGHTS_NOT_CALLED
from travel_agent.flights import extract_flights
from travel_agent.hotels import (
    MAX_HOTELS_PER_CATEGORY,
    categorize_hotels,
    extract_hotels,
)
from travel_agent.hotels import (
    STATUS_NOT_CALLED as HOTELS_NOT_CALLED,
)
from travel_agent.integrations.geoapify import (
    CULTURE_CATEGORY,
    MUSEUM_CATEGORY,
    RESTAURANT_CATEGORIES,
)
from travel_agent.itinerary import (
    _end_minutes,
    _start_minutes,
    finalize_itinerary,
    validate_itinerary,
)
from travel_agent.mcp_client import MCPClient
from travel_agent.mcp_servers.env import server_env
from travel_agent.paths import project_root
from travel_agent.places import (
    STATUS_VALID,
    allows_llm_fallback,
    extract_places,
    merge_places,
    normalize_name,
    place_status_note,
    target_place_count,
)
from travel_agent.schemas import (
    DailyWeather,
    FlightOption,
    HotelOption,
    ItineraryActivity,
    ItineraryDay,
    Place,
    TravelPlan,
    TravelRequest,
    WeatherForecast,
    is_valid_telegram_chat_id,
)
from travel_agent.selection import (
    TransportCandidate,
    TransportSelection,
    _budget_amount,
    _comparable_total,
    _remaining_hotel_budget,
    build_candidates,
    select_candidate,
    select_transport_options,
)
from travel_agent.state import TravelState
from travel_agent.weather import (
    extract_weather,
    weather_notes,
)

logger = logging.getLogger(__name__)

PROJECT_ROOT = project_root()

NOTIFICATION_SERVER_MODULE = "travel_agent.mcp_servers.travel_notification.server"

# Upper bound on the number of researched places handed to the itinerary agent.
# The actual limit scales with the trip length (see ``_place_prompt_limit``) so a
# longer trip is not truncated to the same tiny set as a weekend break.
MAX_PLACES_IN_PROMPT = 60
MAX_ITINERARY_ATTEMPTS = 3
MAX_ITINERARY_CORRECTIONS = 2
MAX_RETRY_DELAY_SECONDS = 60.0
_RETRY_DELAY_PATTERN = re.compile(
    r"retry[^0-9]*([0-9]+(?:\.[0-9]+)?)\s*s", re.IGNORECASE
)


def _transport_prompt(request: TravelRequest) -> str:
    request_json = request.model_dump_json(indent=2, exclude={"telegram_chat_id"})
    return (
        "Research transport for this trip.\n\n"
        f"{UNTRUSTED_DATA_INTRO}\n\n{untrusted_block(request_json)}\n\n"
        "First geocode the origin and destination cities and find the "
        "international airports near each (using the discovered IATA codes), "
        "then find flight options for the exact origin, destination and dates, "
        "and hotel options for the destination and stay dates. Use only the "
        "available tools and report only what they return."
    )


_RESTAURANT_INTERESTS = frozenset(
    {
        "food",
        "local food",
        "cuisine",
        "dining",
        "restaurant",
        "restaurants",
        "eat",
        "eating",
    }
)


def _destination_prompt(request: TravelRequest) -> str:
    food_requested = any(
        term.strip().lower() in _RESTAURANT_INTERESTS
        for term in request.interests
        if term.strip()
    )
    restaurant_guidance = (
        "Include restaurants that reflect local food. "
        if food_requested
        else "Include restaurants only if they suit the request. "
    )
    restaurant_search_guidance = (
        "Since the traveller is interested in food, include "
        if food_requested
        else "Include "
    )
    target = target_place_count(len(_trip_dates(request)))
    request_json = request.model_dump_json(indent=2, exclude={"telegram_chat_id"})
    return (
        "Research the destination for this trip.\n\n"
        f"{UNTRUSTED_DATA_INTRO}\n\n{untrusted_block(request_json)}\n\n"
        "The traveller's interests are listed in the untrusted data above. Seek "
        "a balanced selection that reflects them: include relevant historical "
        "and architectural landmarks, not only museums. Avoid returning many "
        "near-duplicate memorials, sculptures or generic attractions, and prefer "
        "meaningful places over generic points of interest. "
        f"{restaurant_guidance}"
        "Use the interests to decide which attractions, museums, historic "
        "buildings, landmarks and restaurants to search for, and to select the "
        "most relevant places.\n\n"
        "Resolve the destination coordinates, then research places with the "
        "single `search_places` tool. Run sightseeing searches with the "
        "sightseeing categories. "
        f"{restaurant_search_guidance}"
        "restaurant searches with the restaurant categories only when "
        "appropriate, and never mix the two in one call. Use the default wide "
        "radius (omit `radius`) so attractions beyond the city centre are "
        "included. Aim "
        f"for about {target} places in total (roughly 3-5 per trip day) and pass "
        f"`limit={target}` to `search_places`.\n\n"
        "Retrieve the weather forecast with `get_weather_forecast` "
        "for the destination coordinates and the exact trip dates: "
        f"start_date={request.departure_date.isoformat()} and "
        f"end_date={request.return_date.isoformat()}. Do not use any other dates. "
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


def _place_summary(place: Place, cluster: int | None = None) -> dict[str, Any]:
    """Return only the place fields useful for itinerary planning.

    ``cluster`` is an optional, non-persistent area identifier so the model can
    group nearby activities into the same day.
    """
    summary: dict[str, Any] = {
        "name": place.name,
        "category": place.category,
        "latitude": place.latitude,
        "longitude": place.longitude,
        "description": place.description,
        "rating": place.rating,
        "estimated_visit_duration_minutes": place.estimated_visit_duration_minutes,
    }
    if cluster is not None:
        summary["area"] = cluster
    return summary


def _weather_summary(
    weather: WeatherForecast, request: TravelRequest
) -> dict[str, Any] | None:
    """Return the forecast days that fall within the trip, or None."""
    days = [
        {
            "date": day.date.isoformat(),
            "temperature_max": day.temperature_max,
            "temperature_min": day.temperature_min,
            "precipitation_probability": day.precipitation_probability,
            "precipitation_intensity": day.precipitation_intensity,
            "wind_speed_max": day.wind_speed_max,
        }
        for day in weather.days
        if request.departure_date <= day.date <= request.return_date
    ]
    if not days:
        return None
    return {"timezone": weather.timezone, "days": days}


_ARTWORK_CATEGORY = "tourism.attraction.artwork"
_ATTRACTION_CATEGORY = "tourism.attraction"
_RESTAURANT_CATEGORY = RESTAURANT_CATEGORIES[0]
_ARTWORK_WORDS = (
    "sculpture",
    "memorial",
    "statue",
    "monument",
    "artwork",
    "art installation",
    "fountain",
)

# Additive relevance score components (documented; the total is roughly 0..1).
# Interest must outweigh the full rating range so a relevant place beats a
# higher-rated irrelevant one.
_INTEREST_WEIGHT = 0.5
_RATING_WEIGHT = 0.25
_CATEGORY_WEIGHT = 0.25
# Penalty applied to generic artwork that does not match a stated interest.
_ARTWORK_PENALTY = 0.4
# Missing ratings score neutrally rather than being disqualified.
_NEUTRAL_RATING = 0.5
# Places below this score are dropped from the itinerary prompt.
_MIN_RELEVANCE_SCORE = 0.15

# Category prior: museums, attractions and historic sights are the primary
# sightseeing value, cultural venues are close behind, restaurants are meal
# stops, generic artwork is weakest, unknown is neutral. Matching is
# prefix-aware (see ``_category_prior``), so leaf categories such as
# ``tourism.sights.castle`` inherit their parent's prior.
_CATEGORY_PRIORS = {
    MUSEUM_CATEGORY: 1.0,
    _ATTRACTION_CATEGORY: 1.0,
    "tourism.sights": 1.0,
    "heritage": 0.9,
    CULTURE_CATEGORY: 0.9,
    _RESTAURANT_CATEGORY: 0.8,
    _ARTWORK_CATEGORY: 0.2,
}
_DEFAULT_CATEGORY_PRIOR = 0.6

# Extra penalty applied to generic artwork that does match a stated interest, so
# a memorial or sculpture does not outrank a clearly relevant historic landmark.
_ARTWORK_MATCHED_PENALTY = 0.1

# Explicit interest-to-category mapping, restricted to categories the Geoapify
# integration genuinely supports. Breadth matters: broad interests such as
# history or architecture have no category entry, so they are matched through
# the textual concepts in ``_INTEREST_TERM_MAP`` rather than treating every
# attraction as relevant.
_INTEREST_CATEGORY_MAP = {
    "museum": MUSEUM_CATEGORY,
    "museums": MUSEUM_CATEGORY,
    "gallery": CULTURE_CATEGORY,
    "galleries": CULTURE_CATEGORY,
    "art": _ARTWORK_CATEGORY,
    "arts": _ARTWORK_CATEGORY,
    "artwork": _ARTWORK_CATEGORY,
    "sculpture": _ARTWORK_CATEGORY,
    "sculptures": _ARTWORK_CATEGORY,
    "food": _RESTAURANT_CATEGORY,
    "local food": _RESTAURANT_CATEGORY,
    "restaurant": _RESTAURANT_CATEGORY,
    "restaurants": _RESTAURANT_CATEGORY,
    "cuisine": _RESTAURANT_CATEGORY,
    "dining": _RESTAURANT_CATEGORY,
}

# Textual concepts matched (word-boundary aware) against a place's name,
# category and description. Only concepts, never invented category identifiers.
_INTEREST_TERM_MAP: dict[str, tuple[str, ...]] = {
    "history": (
        "historic",
        "historical",
        "heritage",
        "castle",
        "palace",
        "fort",
        "fortress",
        "abbey",
        "cathedral",
        "church",
        "chapel",
        "monument",
        "memorial",
        "ruins",
        "landmark",
        "tower",
        "medieval",
        "roman",
    ),
    "architecture": (
        "architecture",
        "architectural",
        "building",
        "cathedral",
        "church",
        "chapel",
        "tower",
        "bridge",
        "palace",
        "hall",
        "castle",
        "gothic",
        "baroque",
        "modernist",
    ),
    "museum": ("museum", "gallery", "exhibition"),
    "museums": ("museum", "gallery", "exhibition"),
    "gallery": ("gallery", "exhibition"),
    "galleries": ("gallery", "exhibition"),
    "art": ("art", "gallery", "sculpture", "exhibition", "artwork"),
    "arts": ("art", "gallery", "sculpture", "exhibition", "artwork"),
    "food": (
        "restaurant",
        "bistro",
        "cafe",
        "market",
        "food",
        "cuisine",
        "dining",
        "eatery",
        "brasserie",
        "trattoria",
        "tavern",
    ),
    "local food": (
        "restaurant",
        "bistro",
        "cafe",
        "market",
        "food",
        "cuisine",
        "dining",
        "eatery",
    ),
    "nature": (
        "park",
        "garden",
        "botanical",
        "nature",
        "reserve",
        "forest",
        "lake",
        "river",
        "meadow",
    ),
    "shopping": ("market", "shopping", "mall", "boutique", "store", "arcade", "shop"),
    "nightlife": ("bar", "pub", "nightclub", "nightlife", "club", "cocktail", "lounge"),
}

# Greedy geographic cohesion: a place joins the current cluster when it is
# within this radius of the running cluster centroid, otherwise it seeds a new
# cluster. 2 km approximates a walkable neighbourhood.
_CLUSTER_RADIUS_KM = 2.0
# Coordinates are rounded to this many decimals (~11 m) for duplicate detection.
_DEDUPE_COORDINATES_PRECISION = 4


@dataclass(frozen=True)
class PlaceSelection:
    """Places chosen for the itinerary prompt plus selection diagnostics."""

    places: list[Place]
    clusters: list[int]
    available: int
    excluded_relevance: int
    excluded_duplicates: int
    fallback_used: bool

    @property
    def selected(self) -> int:
        return len(self.places)

    def notes(self) -> list[str]:
        """Concise diagnostics using the project's note conventions."""
        notes: list[str] = []
        if self.fallback_used:
            notes.append(
                "Place relevance filtering excluded every candidate; fell back "
                "to the best available researched places."
            )
        notes.append(
            f"Place selection: {self.selected} of {self.available} places "
            f"prepared for the itinerary "
            f"({self.excluded_relevance} excluded as low-relevance, "
            f"{self.excluded_duplicates} duplicates removed)."
        )
        return notes


def _interest_terms(interests: list[str]) -> list[str]:
    """Normalize interests into lowercase, non-empty search terms."""
    return [term.strip().lower() for term in interests if term.strip()]


def _word_match(term: str, text: str) -> bool:
    """Case-insensitive whole-word (or whole-phrase) match."""
    return re.search(rf"\b{re.escape(term)}\b", text) is not None


def _matches_interest(place: Place, terms: list[str]) -> bool:
    """Return True when the place matches any interest term.

    Matching is word-boundary aware (so ``art`` does not match ``quarter``). Each
    interest is matched against its own text and against the curated concepts in
    :data:`_INTEREST_TERM_MAP`, and the explicitly supported category in
    :data:`_INTEREST_CATEGORY_MAP`. ``terms`` must already be normalized by
    :func:`_interest_terms`.
    """
    if not terms:
        return False
    text = f"{place.name} {place.category} {place.description or ''}".lower()
    category = place.category.lower()
    for term in terms:
        if _word_match(term, text):
            return True
        for concept in _INTEREST_TERM_MAP.get(term, ()):
            if _word_match(concept, text):
                return True
        mapped = _INTEREST_CATEGORY_MAP.get(term)
        if mapped and (category == mapped or category.startswith(mapped + ".")):
            return True
    return False


def _is_generic_artwork(place: Place) -> bool:
    """Return True for generic artworks, sculptures and memorials."""
    if place.category.lower() == _ARTWORK_CATEGORY:
        return True
    text = f"{place.name} {place.description or ''}".lower()
    return any(word in text for word in _ARTWORK_WORDS)


def _normalized_rating(place: Place) -> float:
    if place.rating is None:
        return _NEUTRAL_RATING
    return max(0.0, min(place.rating / 5.0, 1.0))


def _category_prior(place: Place) -> float:
    """Return the category prior, matching leaf categories to their parent.

    A category contributes its own prior or, when it is a leaf (for example
    ``tourism.sights.castle``), the prior of its nearest configured ancestor.
    The most specific match wins so ``tourism.attraction.artwork`` keeps its low
    artwork prior instead of inheriting the attraction prior.
    """
    category = place.category.lower()
    matches = [
        key
        for key in _CATEGORY_PRIORS
        if category == key or category.startswith(key + ".")
    ]
    if not matches:
        return _DEFAULT_CATEGORY_PRIOR
    return _CATEGORY_PRIORS[max(matches, key=len)]


def _relevance_score(place: Place, terms: list[str]) -> float:
    """Additive relevance score (documented weights; roughly 0..1).

    Components: interest match, normalized rating, category prior, and a
    penalty for generic artwork. Unmatched artwork takes the larger penalty (and
    is excluded outright); matched artwork takes a smaller penalty so a memorial
    or sculpture does not outrank a clearly relevant historic landmark.
    """
    matched = _matches_interest(place, terms)
    score = 0.0
    if matched:
        score += _INTEREST_WEIGHT
    score += _RATING_WEIGHT * _normalized_rating(place)
    score += _CATEGORY_WEIGHT * _category_prior(place)
    if _is_generic_artwork(place):
        score -= _ARTWORK_MATCHED_PENALTY if matched else _ARTWORK_PENALTY
    return score


def _is_relevant(place: Place, terms: list[str]) -> bool:
    """Return True when the place passes the relevance filter."""
    if _is_generic_artwork(place) and not _matches_interest(place, terms):
        return False
    return _relevance_score(place, terms) >= _MIN_RELEVANCE_SCORE


def _relevance_sort_key(place: Place, terms: list[str]) -> tuple[float, float, str]:
    """Deterministic order: score desc, rating desc, name asc."""
    return (-_relevance_score(place, terms), -(place.rating or 0.0), place.name.lower())


def _place_dedupe_key(place: Place) -> tuple[str, float | None, float | None]:
    """Deterministic duplicate key: normalized name plus rounded coordinates."""
    latitude = (
        round(place.latitude, _DEDUPE_COORDINATES_PRECISION)
        if place.latitude is not None
        else None
    )
    longitude = (
        round(place.longitude, _DEDUPE_COORDINATES_PRECISION)
        if place.longitude is not None
        else None
    )
    return (normalize_name(place.name), latitude, longitude)


def _deduplicate_places(places: list[Place]) -> tuple[list[Place], int]:
    """Collapse duplicate places by name and rounded coordinates (first-seen)."""
    seen: set[tuple[str, float | None, float | None]] = set()
    unique: list[Place] = []
    removed = 0
    for place in places:
        key = _place_dedupe_key(place)
        if key in seen:
            removed += 1
            continue
        seen.add(key)
        unique.append(place)
    return unique, removed


def _coordinates(place: Place) -> tuple[float, float] | None:
    if place.latitude is None or place.longitude is None:
        return None
    return (place.latitude, place.longitude)


def _distance_km(first: tuple[float, float], second: tuple[float, float]) -> float:
    """Great-circle distance in kilometres."""
    lat1, lon1 = first
    lat2, lon2 = second
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def _within_radius(place: Place, centroid: tuple[float, float]) -> bool:
    coords = _coordinates(place)
    if coords is None:
        return False
    return _distance_km(coords, centroid) <= _CLUSTER_RADIUS_KM


def _choose_index(
    remaining: list[Place],
    pool: list[int],
    seen_categories: set[str],
) -> int:
    """Pick the best candidate from ``pool``, preferring a new category."""
    for index in pool:
        if remaining[index].category not in seen_categories:
            return index
    return pool[0]


def _cohesive_selection(
    ordered: list[Place], limit: int
) -> tuple[list[Place], list[int]]:
    """Greedily select places, preferring nearby candidates and diversity.

    ``ordered`` is already sorted best-first. Each pick prefers the best
    remaining candidate within ``_CLUSTER_RADIUS_KM`` of the running cluster
    centroid and a category not yet used; when nothing is nearby, the best
    remaining candidate seeds a new cluster. Candidates without coordinates are
    still eligible when nothing located is nearby. Bounded by ``limit``.
    """
    selected: list[Place] = []
    clusters: list[int] = []
    remaining = list(ordered)
    seen_categories: set[str] = set()
    centroid: tuple[float, float] | None = None
    cluster_coords: list[tuple[float, float]] = []
    cluster_id = -1

    while remaining and len(selected) < limit:
        pool: list[int]
        new_cluster = False
        if centroid is not None:
            nearby = [
                index
                for index, place in enumerate(remaining)
                if _within_radius(place, centroid)
            ]
            if nearby:
                pool = nearby
            else:
                pool = list(range(len(remaining)))
                new_cluster = True
        else:
            pool = list(range(len(remaining)))
            new_cluster = True

        index = _choose_index(remaining, pool, seen_categories)
        place = remaining.pop(index)
        if new_cluster:
            cluster_id += 1
            cluster_coords = []
        selected.append(place)
        clusters.append(cluster_id)
        seen_categories.add(place.category)

        coords = _coordinates(place)
        if coords is not None:
            cluster_coords.append(coords)
            centroid = (
                sum(point[0] for point in cluster_coords) / len(cluster_coords),
                sum(point[1] for point in cluster_coords) / len(cluster_coords),
            )
    return selected, clusters


def _place_prompt_limit(request: TravelRequest) -> int:
    """Return how many places to hand the itinerary agent for this trip.

    Scales with the trip length (roughly 3-5 places per day, see
    :func:`travel_agent.places.target_place_count`) so a longer trip keeps more
    of its researched places instead of being truncated to a fixed small set,
    bounded by :data:`MAX_PLACES_IN_PROMPT`.
    """
    return min(target_place_count(len(_trip_dates(request))), MAX_PLACES_IN_PROMPT)


def _select_places_detailed(
    places: list[Place], interests: list[str], limit: int = MAX_PLACES_IN_PROMPT
) -> PlaceSelection:
    """Rank, filter, deduplicate and cluster places for the itinerary prompt."""
    terms = _interest_terms(interests)
    deduped, removed = _deduplicate_places(list(places))

    candidates = [place for place in deduped if _is_relevant(place, terms)]
    excluded = len(deduped) - len(candidates)

    fallback = False
    pool = candidates
    if not pool and deduped:
        # Never silently drop everything: fall back to the best available.
        pool = deduped
        fallback = True

    ordered = sorted(pool, key=lambda place: _relevance_sort_key(place, terms))
    selected, clusters = _cohesive_selection(ordered, limit)

    if fallback:
        logger.warning(
            "Place relevance filtering excluded every candidate on %d researched "
            "places; falling back to available places.",
            len(places),
        )

    return PlaceSelection(
        places=selected,
        clusters=clusters,
        available=len(places),
        excluded_relevance=excluded,
        excluded_duplicates=removed,
        fallback_used=fallback,
    )


def _select_places(
    places: list[Place], interests: list[str], limit: int = MAX_PLACES_IN_PROMPT
) -> list[Place]:
    """Return the places selected for the itinerary prompt (see detailed version)."""
    return _select_places_detailed(places, interests, limit).places


def _flight_summary(option: FlightOption) -> dict[str, Any]:
    """Return flight fields for the itinerary prompt, omitting missing values."""
    summary: dict[str, Any] = {
        "airline": option.airline,
        "flight_number": option.flight_number,
        "departure_airport": option.departure_airport,
        "arrival_airport": option.arrival_airport,
        "departure_at": option.departure_at.isoformat(),
        "arrival_at": option.arrival_at.isoformat(),
    }
    if option.return_airline is not None:
        summary["return_airline"] = option.return_airline
    if option.return_flight_number is not None:
        summary["return_flight_number"] = option.return_flight_number
    if option.return_departure_airport is not None:
        summary["return_departure_airport"] = option.return_departure_airport
    if option.return_arrival_airport is not None:
        summary["return_arrival_airport"] = option.return_arrival_airport
    if option.return_departure_at is not None:
        summary["return_departure_at"] = option.return_departure_at.isoformat()
    if option.return_arrival_at is not None:
        summary["return_arrival_at"] = option.return_arrival_at.isoformat()
    return summary


def _selected_first(items: list[Any], selected: Any) -> list[Any]:
    """Return ``items`` with ``selected`` moved to the front (identity match).

    Leave the order unchanged when ``selected`` is not one of ``items``.
    """
    if selected is None:
        return list(items)
    rest = [item for item in items if item is not selected]
    if len(rest) == len(items):
        return list(items)
    return [selected, *rest]


def _itinerary_prompt(
    state: TravelState, selection: PlaceSelection | None = None
) -> str:
    """Build a compact itinerary prompt from research summaries."""
    request = state["request"]
    if selection is None:
        selection = _select_places_detailed(
            state.get("places", []),
            request.interests,
            limit=_place_prompt_limit(request),
        )
    selection_pairs = zip(selection.places, selection.clusters, strict=True)
    place_summaries = [
        _place_summary(place, cluster) for place, cluster in selection_pairs
    ]
    hotels = _selected_first(
        state.get("hotel_options", []), state.get("selected_hotel")
    )
    payload: dict[str, Any] = {
        "trip": _request_summary(request),
        "hotels": [_hotel_summary(hotel) for hotel in hotels],
        "places": place_summaries,
    }

    flights = _selected_first(
        state.get("flight_options", []), state.get("selected_flight")
    )
    if flights:
        payload["flights"] = [_flight_summary(option) for option in flights[:4]]

    weather = state.get("weather")
    if weather is not None:
        weather_payload = _weather_summary(weather, request)
        if weather_payload is not None:
            payload["weather"] = weather_payload

    return (
        "Build a day-by-day itinerary from this research. Return exactly one day "
        "for every trip date from the departure date through the return date "
        "inclusive; do not omit dates and do not leave a day empty while "
        "researched places are available. Give every activity an explicit start "
        "(`time`) and end (`end_time`) in HH:MM.\n\n"
        f"{UNTRUSTED_DATA_INTRO}\n\n"
        f"{untrusted_block(json.dumps(payload, indent=2))}\n\n"
        "Weather values, when present, use these units: `temperature_max` and "
        "`temperature_min` are degrees Celsius (°C), `wind_speed_max` is km/h, "
        "`precipitation_intensity` is mm/h, and `precipitation_probability` is a "
        "percentage (%). Never present any other weather code as a description.\n\n"
        "Spread the researched places across all usable trip days, group nearby "
        "places together, avoid unnecessary backtracking and leave realistic "
        "breaks for meals and travel. Aim for roughly 3 to 5 activities on each "
        "full day, and never leave an intermediate day empty while researched "
        "places are still available; distribute the available places instead of "
        "overloading one day. If there are genuinely not enough suitable places "
        "for every day, say so in the notes instead of inventing activities. "
        "Set each activity's `duration_minutes` "
        "(use a place's `estimated_visit_duration_minutes` when provided). "
        "Use only the researched places above as activities. Do not add "
        "walking, taxi or travel entries as activities, and do not calculate "
        "travel distances or durations. Schedule restaurants only as meal "
        "stops, each with a `meal_period` of breakfast, lunch or dinner, and at "
        "most one restaurant per meal period per day. Place each restaurant "
        "within its meal window (breakfast 07:00-10:00, lunch 12:00-15:00, "
        "dinner 18:00-21:00), allowing the walking time to reach it first. "
        "Respect flight times: if an outbound arrival time is known, do not "
        "schedule activities before it; if a return departure time is known, "
        "schedule the final day's activities so they finish before the departure "
        "buffer (about 3 hours) and do not leave the whole return day empty. "
        "Only when a flight time is genuinely unknown, plan that day "
        "conservatively (at most one later activity on the arrival day, and keep "
        "the departure day free). Do not invent flight times or any other values."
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
        "Keep the activities that are already valid and resolve each reported "
        "scheduling problem by re-timing or redistributing the affected "
        "activities. If a restaurant conflicts, reschedule it within its meal "
        "window (breakfast 07:00-10:00, lunch 12:00-15:00, dinner 18:00-21:00), "
        "shifting nearby activities only when needed and keeping at most one "
        "restaurant per meal period. Do not invent restaurants or rename "
        "researched places, and do not repeat the same change without "
        "addressing the underlying issue.\n\n"
        f"{UNTRUSTED_DATA_INTRO}\n\n"
        f"{untrusted_block(json.dumps(payload, indent=2))}"
    )


def initialize(state: TravelState) -> dict[str, Any]:
    """Validate the request and mark the search phase as started."""
    if state.get("request") is None:
        return {
            "status": "failed",
            "errors": ["No TravelRequest was provided to the workflow."],
        }
    return {"status": "searching"}


def _split_agent_result(result: Any) -> tuple[Any, list[Any]]:
    """Split a research-agent factory result into ``(agent, adapters)``.

    The real factories return ``(agent, adapters)`` so the caller can close the
    MCP adapters deterministically; a bare agent (as some tests provide) is
    accepted with no adapters to close.
    """
    if isinstance(result, tuple) and len(result) == 2:
        return result[0], list(result[1])
    return result, []


async def _aclose_mcp_adapters(adapters: list[Any]) -> None:
    """Close each adapter's FastMCP client so its MCP subprocesses are reaped now.

    ``MCPAdapter`` exposes no ``close``; its underlying FastMCP client does
    (``client.close()``), which force-disconnects the session and closes the
    transport, terminating the child processes of every server the adapter owns.
    Called from each research node's ``finally`` so cleanup also runs on
    exceptions and asyncio cancellation. A failure closing one adapter is logged
    and never allowed to skip the others or to override the node's outcome.
    """
    for adapter in adapters:
        client = getattr(adapter, "client", None)
        close = getattr(client, "close", None)
        if not callable(close):
            continue
        try:
            await close()
        except Exception:  # cleanup must not change the node's result
            logger.warning("Failed to close an MCP adapter client")


async def transport_agent(state: TravelState) -> dict[str, Any]:
    """Run the Transport Agent and store flight and hotel options."""
    request = state.get("request")
    if request is None:
        return {}
    if state.get("flight_options") or state.get("hotel_options"):
        return {}

    adapters: list[Any] = []
    try:
        created = await create_transport_agent(request.currency)
        agent, adapters = _split_agent_result(created)
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": _transport_prompt(request)}]}
        )
    except Exception as exc:
        return {
            "errors": [f"Transport Agent failed: {exc}"],
            "notes": ["Flight and hotel research failed; no transport data available."],
        }
    finally:
        await _aclose_mcp_adapters(adapters)

    response = result.get("structured_response")
    if not isinstance(response, TransportResponse):
        return {
            "errors": ["Transport Agent returned no structured result."],
            "notes": ["Flight and hotel research produced no usable data."],
        }

    messages = result.get("messages", [])

    # Flights and hotels are parsed deterministically from the provider payloads;
    # model-authored options are never used when the corresponding search tool
    # was not actually called.
    flight_extraction = extract_flights(
        messages, fallback_currency=str(request.currency)
    )
    hotel_extraction = extract_hotels(messages)

    notes = list(response.notes)
    notes.extend(flight_extraction.notes)

    if flight_extraction.status == FLIGHTS_NOT_CALLED:
        flight_options: list[FlightOption] = []
        notes.append(
            "Flight search was not performed by the Transport Agent; no flight "
            "options are included."
        )
    else:
        flight_options = flight_extraction.flights

    if hotel_extraction.status == HOTELS_NOT_CALLED:
        hotel_options: list[HotelOption] = []
        notes.append(
            "Hotel search was not performed by the Transport Agent; no hotel "
            "options are included."
        )
    else:
        hotel_options = hotel_extraction.hotels

    return {
        "flight_options": flight_options,
        "hotel_options": hotel_options,
        "notes": notes,
    }


async def destination_agent(state: TravelState) -> dict[str, Any]:
    """Run the Destination Agent and store places and the weather forecast."""
    request = state.get("request")
    if request is None:
        return {}
    if state.get("places") or state.get("weather") is not None:
        return {}

    adapters: list[Any] = []
    try:
        created = await create_destination_agent()
        agent, adapters = _split_agent_result(created)
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": _destination_prompt(request)}]}
        )
    except Exception as exc:
        return {
            "errors": [f"Destination Agent failed: {exc}"],
            "notes": [
                "Destination research failed; no places or weather available.",
                "Weather forecast is not available yet for the selected travel dates.",
            ],
        }
    finally:
        await _aclose_mcp_adapters(adapters)

    response = result.get("structured_response")
    if not isinstance(response, DestinationResponse):
        return {
            "errors": ["Destination Agent returned no structured result."],
            "notes": [
                "Destination research produced no usable data.",
                "Weather forecast is not available yet for the selected travel dates.",
            ],
        }

    # Prefer places parsed deterministically from the Geoapify tool payloads.
    # The model's places are only trusted when the search was genuinely
    # unavailable (not called, or failed); unusable results are never treated as
    # permission to fall back to model-authored places.
    extraction = extract_places(result.get("messages", []))
    if extraction.status == STATUS_VALID:
        places = merge_places(extraction.places, response.places)
    elif allows_llm_fallback(extraction.status):
        places = merge_places([], response.places)
    else:
        places = []

    # Weather is optional enrichment parsed deterministically from the
    # Infoplaza tool payloads; model-authored weather is never trusted. The
    # request dates restrict the parsed days to the trip period.
    weather_extraction = extract_weather(result.get("messages", []), request)
    weather = weather_extraction.forecast

    notes = list(response.notes)
    status_note = place_status_note(extraction.status)
    if status_note is not None:
        notes.append(status_note)
    notes.extend(weather_notes(weather_extraction, request))

    return {
        "places": places,
        "weather": weather,
        "notes": notes,
    }


def _selection_request_summary(request: TravelRequest) -> dict[str, Any]:
    """Return only the request fields the Selection Agent needs."""
    return {
        "origin": request.origin,
        "destination": request.destination,
        "departure_date": request.departure_date.isoformat(),
        "return_date": request.return_date.isoformat(),
        "adults": request.adults,
        "currency": request.currency,
        "total_budget": (
            str(request.total_budget) if request.total_budget is not None else None
        ),
        "interests": request.interests,
        "travel_pace": request.travel_pace,
        "hotel_preferences": request.hotel_preferences,
    }


def _candidate_payload(candidate: TransportCandidate) -> dict[str, Any]:
    """Return compact, normalized candidate data (no raw provider payloads)."""
    flight = candidate.flight
    hotel = candidate.hotel
    return {
        "id": candidate.id,
        "flight": {
            "airline": flight.airline,
            "flight_number": flight.flight_number,
            "stops": flight.stops,
            "duration_minutes": flight.duration_minutes,
            "departure_at": flight.departure_at.isoformat(),
            "arrival_at": flight.arrival_at.isoformat(),
            "has_return": flight.has_return,
        },
        "hotel": {
            "name": hotel.name,
            "hotel_class": hotel.hotel_class,
            "rating": float(hotel.rating) if hotel.rating is not None else None,
            "review_count": hotel.review_count,
            "price_per_night": (
                str(hotel.price_per_night)
                if hotel.price_per_night is not None
                else None
            ),
            "amenities": hotel.amenities,
        },
        "total_price": str(candidate.total) if candidate.total is not None else None,
        "within_budget": candidate.within_budget,
        "currency": candidate.currency,
    }


def _selection_prompt(
    candidates: list[TransportCandidate], request: TravelRequest
) -> str:
    payload = {
        "request": _selection_request_summary(request),
        "combinations": [_candidate_payload(candidate) for candidate in candidates],
    }
    return (
        "Choose the single best flight and hotel combination for this trip.\n\n"
        f"{UNTRUSTED_DATA_INTRO}\n\n"
        f"{untrusted_block(json.dumps(payload, indent=2))}\n\n"
        "Return the `combination_id` of exactly one combination from the list "
        "above, with a short explanation. Do not invent ids, options or prices."
    )


async def _select_with_model(
    selection: TransportSelection,
    request: TravelRequest,
    places: list[Place] | None,
    city_centre: tuple[float, float] | None,
) -> tuple[TransportCandidate, str] | None:
    """Ask the Selection Agent to choose; return ``(candidate, explanation)``.

    Returns ``None`` (so the caller keeps the deterministic selection) when there
    are fewer than two eligible candidates, the model is unavailable or errors, the
    response is not structured, or the chosen id is invalid or over budget. Rate
    limits are not retried, to conserve the free-tier quota.
    """
    candidates = build_candidates(
        selection.flights,
        selection.hotels,
        request,
        places=places,
        city_centre=city_centre,
    )
    if len(candidates) < 2:
        return None
    try:
        agent = await create_selection_agent()
        result = await agent.ainvoke(
            {
                "messages": [
                    {"role": "user", "content": _selection_prompt(candidates, request)}
                ]
            }
        )
    except Exception as exc:
        logger.warning(
            "Selection Agent unavailable; using deterministic selection: %s", exc
        )
        return None

    choice = result.get("structured_response") if isinstance(result, dict) else None
    if not isinstance(choice, SelectionChoice):
        logger.warning(
            "Selection Agent returned no structured choice; using deterministic "
            "selection."
        )
        return None
    candidate = select_candidate(candidates, choice.combination_id, request)
    if candidate is None:
        logger.warning(
            "Selection Agent chose an invalid combination id %r; using "
            "deterministic selection.",
            choice.combination_id,
        )
        return None
    return candidate, choice.explanation


def _remaining_budget_note(
    flight: FlightOption | None,
    hotels: list[HotelOption],
    request: TravelRequest,
) -> str | None:
    """Note that no hotel fits the remaining budget after the final flight.

    Computed from the actually selected flight (after any model override) so the
    note never references a flight that is no longer selected, and only when the
    remaining budget is known and comparable.
    """
    if flight is None:
        return None
    remaining = _remaining_hotel_budget(flight, request)
    if remaining is None:
        return None
    currency = request.currency
    if any(
        hotel.currency == currency
        and hotel.price_total is not None
        and hotel.price_total <= remaining
        for hotel in hotels
    ):
        return None
    return (
        "No available accommodation fits the remaining budget of "
        f"{remaining} {currency} after the selected flight "
        f"({flight.price} {currency}); the closest alternatives are shown."
    )


_OVERRUN_NOTE_PREFIX = "The selected flight and hotel total"


def _budget_overrun_note(
    flight: FlightOption | None, hotel: HotelOption | None, request: TravelRequest
) -> str | None:
    """Note the final selection's over-budget amount, or ``None`` when it fits.

    Computed from the actually selected flight and hotel (after any model
    override), so the note never goes stale, and only when both prices are
    comparable in the requested currency.
    """
    if flight is None or hotel is None:
        return None
    budget = _budget_amount(request)
    if budget is None:
        return None
    total = _comparable_total(flight, hotel, request.currency)
    if total is None or total <= budget:
        return None
    return (
        f"{_OVERRUN_NOTE_PREFIX} {total} {request.currency}, which is "
        f"{total - budget} {request.currency} over the requested budget of "
        f"{budget} {request.currency}."
    )


async def rank_hotels(state: TravelState) -> dict[str, Any]:
    """Select the best flight + hotel combination (deterministic, model-assisted).

    Runs after both research agents and before the Itinerary Agent. Python builds
    the candidate combinations and the deterministic selection; when at least two
    eligible candidates exist and the model is available, the Selection Agent picks
    one and its valid id overrides the deterministic choice. Any failure keeps the
    deterministic selection, so the budget is respected by default without being a
    hard ceiling. The chosen combination leads ``hotel_options`` and is exposed
    through ``selected_flight``/``selected_hotel``; a note records the overrun when
    the final selection exceeds the requested budget.
    """
    request = state.get("request")
    if request is None:
        return {}
    flights = state.get("flight_options", [])
    hotels = state.get("hotel_options", [])
    if not flights and not hotels:
        return {}

    weather = state.get("weather")
    centre = (weather.latitude, weather.longitude) if weather is not None else None
    places = state.get("places")

    selection = select_transport_options(
        flights, hotels, request, places=places, city_centre=centre
    )

    chosen = await _select_with_model(selection, request, places, centre)
    if chosen is not None:
        candidate, explanation = chosen
        selection = TransportSelection(
            flights=_selected_first(selection.flights, candidate.flight),
            hotels=_selected_first(selection.hotels, candidate.hotel),
            selected_flight=candidate.flight,
            selected_hotel=candidate.hotel,
            notes=[*selection.notes, f"Flight and hotel selection: {explanation}"],
        )

    # State the final selection's budget facts from the chosen options, so a
    # model override cannot leave a stale "cheapest was selected" claim behind.
    notes = list(selection.notes)
    remaining_note = _remaining_budget_note(
        selection.selected_flight, selection.hotels, request
    )
    if remaining_note is not None:
        notes.append(remaining_note)
    overrun = _budget_overrun_note(
        selection.selected_flight, selection.selected_hotel, request
    )
    if overrun is not None:
        notes.append(overrun)

    update: dict[str, Any] = {"hotel_options": selection.hotels}
    if selection.selected_flight is not None:
        update["selected_flight"] = selection.selected_flight
    if selection.selected_hotel is not None:
        update["selected_hotel"] = selection.selected_hotel
    if notes:
        update["notes"] = notes
    return update


def _has_research(state: TravelState) -> bool:
    return bool(
        state.get("flight_options")
        or state.get("hotel_options")
        or state.get("places")
        or state.get("weather") is not None
    )


def _is_rate_limit_error(exc: Exception) -> bool:
    """Return True for provider rate-limit (HTTP 429 / RESOURCE_EXHAUSTED) errors."""
    if getattr(exc, "code", None) == 429 or getattr(exc, "status_code", None) == 429:
        return True
    text = str(exc).upper()
    return "429" in text or "RESOURCE_EXHAUSTED" in text


def _retry_delay_seconds(exc: Exception, attempt: int) -> float:
    """Respect the provider's suggested retry delay, else use exponential backoff."""
    delay = getattr(exc, "retry_delay", None)
    if isinstance(delay, (int, float)):
        return min(float(delay), MAX_RETRY_DELAY_SECONDS)
    match = _RETRY_DELAY_PATTERN.search(str(exc))
    if match:
        return min(float(match.group(1)), MAX_RETRY_DELAY_SECONDS)
    return float(2**attempt)


async def _invoke_itinerary_agent(agent: Any, prompt: str) -> Any:
    """Invoke the agent, retrying temporary provider rate-limit errors."""
    payload = {"messages": [{"role": "user", "content": prompt}]}
    for attempt in range(1, MAX_ITINERARY_ATTEMPTS + 1):
        try:
            return await agent.ainvoke(payload)
        except Exception as exc:
            if attempt >= MAX_ITINERARY_ATTEMPTS or not _is_rate_limit_error(exc):
                raise
            delay = _retry_delay_seconds(exc, attempt)
            logger.warning(
                "Itinerary Agent hit a provider rate limit (attempt %d/%d); "
                "retrying in %.1fs",
                attempt,
                MAX_ITINERARY_ATTEMPTS,
                delay,
            )
            await asyncio.sleep(delay)
    raise RuntimeError("Itinerary Agent retry loop exited unexpectedly.")


def _geography_server_params() -> StdioServerParameters:
    settings = get_settings()
    return StdioServerParameters(
        command="uv",
        args=[
            "run",
            "--no-sync",
            "--project",
            str(PROJECT_ROOT),
            "python",
            "-m",
            "travel_agent.mcp_servers.travel_geography.server",
        ],
        env=server_env(
            {
                "PYTHONPATH": str(PROJECT_ROOT / "src"),
                "OPENROUTESERVICE_API_KEY": settings.openrouteservice_api_key,
            }
        ),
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


def _has_verified_coordinates(activity: ItineraryActivity) -> bool:
    """Return True for coordinates that came from a Geoapify-confirmed place."""
    return activity.coordinates_verified and _has_coordinates(activity)


_TRANSIT_PREFIXES = ("walk to ", "walking to ", "travel to ", "taxi to ")


def _activity_match_key(name: str) -> str:
    """Normalize an activity name for matching against researched places.

    Leading transit prefixes such as ``walk to`` or ``taxi to`` are stripped as
    a defensive fallback so a transit-style label can still resolve to the real
    place it refers to. Only exact normalized matches are used; partial or vague
    matches are intentionally not attempted, to avoid associating an activity
    with the wrong place.
    """
    normalized = normalize_name(name)
    for prefix in _TRANSIT_PREFIXES:
        if normalized.startswith(prefix):
            return normalized[len(prefix) :].strip()
    return normalized


def _backfill_activity_coordinates(
    days: list[ItineraryDay], places: list[Place]
) -> tuple[list[ItineraryDay], list[str]]:
    """Align activities with matched research places.

    Activities are matched to places by normalized (case-insensitive,
    whitespace-collapsed) name. When a place matches, its category and
    coordinates are treated as authoritative: the researched coordinates
    replace any the model supplied, and the researched category overwrites any
    conflicting category. Existing coordinates are preserved only when the
    matched place carries none. Activities that cannot be matched are left
    unchanged (including their category and coordinates) and are reported in
    the notes. Nothing is invented.
    """
    notes: list[str] = []
    by_name: dict[str, Place] = {}
    for place in places:
        by_name.setdefault(normalize_name(place.name), place)

    updated: list[ItineraryDay] = []
    for day in days:
        activities: list[ItineraryActivity] = []
        for activity in day.activities:
            match = by_name.get(_activity_match_key(activity.name))
            if match is None:
                notes.append(
                    f"No research place matched activity '{activity.name}' on "
                    f"{day.date}; its category and coordinates were left unchanged."
                )
                # Only a Geoapify-confirmed place can make coordinates verified.
                activities.append(
                    activity.model_copy(update={"coordinates_verified": False})
                )
                continue
            verified = bool(
                match.coordinates_verified
                and match.latitude is not None
                and match.longitude is not None
            )
            update: dict[str, Any] = {
                "category": match.category,
                "coordinates_verified": verified,
            }
            if match.latitude is not None and match.longitude is not None:
                update["latitude"] = match.latitude
                update["longitude"] = match.longitude
            activities.append(activity.model_copy(update=update))
        updated.append(day.model_copy(update={"activities": activities}))
    return updated, notes


_ROUTE_STATUS_PHRASES = (
    "distance matrix",
    "direction tool",
    "directions tool",
    "routing tool",
    "routing tools",
    "route tool",
    "route calculation",
    "routing api",
    "directions api",
    "openrouteservice",
    "open route service",
    "distances and durations",
    "travel distances and durations",
)


def _is_route_status_note(note: str) -> bool:
    """Return True for model notes that claim routing or distances were computed.

    Route status is reported deterministically by :func:`_apply_routes`, so any
    model-authored claim about routing tools, distances or durations is dropped
    rather than trusted.
    """
    text = note.lower()
    return any(phrase in text for phrase in _ROUTE_STATUS_PHRASES)


def _dedupe_notes(notes: list[str]) -> list[str]:
    """Return unique notes in their original order, dropping exact duplicates."""
    seen: set[str] = set()
    unique: list[str] = []
    for note in notes:
        if note in seen:
            continue
        seen.add(note)
        unique.append(note)
    return unique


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
    processed: int,
    with_coordinates: int,
    verified: int,
    candidates: int,
    calculated: int,
) -> str:
    """Describe, deterministically, what route calculation actually did."""
    note = (
        f"Route calculation: {processed} itinerary activities processed, "
        f"{with_coordinates} with coordinates ({verified} verified), "
        f"{candidates} consecutive pair(s) eligible, "
        f"{calculated} route(s) calculated."
    )
    if candidates == 0:
        note += (
            " No routes were calculated because no two consecutive activities "
            "on the same day had verified coordinates."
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

    # Clear any previous route values first so the returned data always
    # describes the current activity sequence and never carries stale legs from
    # a predecessor that no longer exists.
    for day in updated:
        for index, activity in enumerate(day.activities):
            if (
                activity.travel_distance_km is not None
                or activity.travel_duration_minutes is not None
            ):
                day.activities[index] = activity.model_copy(
                    update={
                        "travel_distance_km": None,
                        "travel_duration_minutes": None,
                    }
                )

    processed = sum(len(day.activities) for day in updated)
    with_coordinates = sum(
        1
        for day in updated
        for activity in day.activities
        if _has_coordinates(activity)
    )
    verified_coordinates = sum(
        1
        for day in updated
        for activity in day.activities
        if _has_verified_coordinates(activity)
    )

    candidates = 0
    calculated = 0
    skipped_unverified: list[date] = []

    planned: list[
        tuple[ItineraryDay, list[tuple[int, int, int]], list[tuple[float, float]]]
    ] = []
    for day in updated:
        located: list[tuple[int, float, float]] = []
        for index, activity in enumerate(day.activities):
            latitude = activity.latitude
            longitude = activity.longitude
            if not activity.coordinates_verified:
                continue
            if latitude is None or longitude is None:
                continue
            located.append((index, latitude, longitude))

        pairs = [
            (slot - 1, slot, located[slot][0])
            for slot in range(1, len(located))
            if located[slot][0] == located[slot - 1][0] + 1
        ]
        candidates += len(pairs)
        if pairs:
            coordinates = [(latitude, longitude) for _, latitude, longitude in located]
            planned.append((day, pairs, coordinates))
        elif not located and any(
            _has_coordinates(activity) for activity in day.activities
        ):
            # Coordinates exist for this day but none are Geoapify-verified, so
            # its routes are intentionally not calculated.
            skipped_unverified.append(day.date)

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

    if skipped_unverified:
        dates = ", ".join(str(day) for day in skipped_unverified)
        notes.append(
            "Route calculation skipped on "
            f"{len(skipped_unverified)} day(s) with model-suggested (unverified) "
            f"coordinates: {dates}."
        )

    notes.append(
        _route_observability_note(
            processed,
            with_coordinates,
            verified_coordinates,
            candidates,
            calculated,
        )
    )
    return updated, notes


async def _prepare_itinerary(
    days: list[ItineraryDay], places: list[Place]
) -> tuple[list[ItineraryDay], list[str], list[str]]:
    """Backfill coordinates from research, then compute deterministic routes.

    Routes are calculated before validation so the itinerary is checked against
    the real ORS travel durations. Coordinates and route values are stored on
    the arriving activity. Coordinate and route notes are returned separately so
    the route notes can be recomputed against the finalized itinerary.
    """
    days, coordinate_notes = _backfill_activity_coordinates(days, places)
    days, route_notes = await _apply_routes(days)
    return days, coordinate_notes, route_notes


async def itinerary_agent(state: TravelState) -> dict[str, Any]:
    """Run the Itinerary Agent, then route and validate deterministically.

    The LLM plans activities only. After every LLM response the application
    backfills coordinates and calculates ORS routes, then validates the
    itinerary against the real travel durations; corrections repeat this cycle,
    so route calculations are never duplicated within a single pass.
    """
    if state.get("itinerary"):
        return {}

    if not _has_research(state):
        return {
            "status": "failed",
            "errors": [
                "Itinerary generation skipped: no research results were available."
            ],
        }

    request = state["request"]
    places = state.get("places", [])
    selection = _select_places_detailed(
        places, request.interests, limit=_place_prompt_limit(request)
    )

    try:
        agent = await create_itinerary_agent()
        result = await _invoke_itinerary_agent(
            agent, _itinerary_prompt(state, selection)
        )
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

    flights = state.get("flight_options")

    # Model notes describe whatever itinerary the model last produced; a
    # successful correction supersedes the previous response, so only the final
    # accepted response's notes are kept.
    model_notes = list(response.notes)
    selection_notes = list(selection.notes())

    days, coordinate_notes, route_notes = await _prepare_itinerary(
        response.days, places
    )
    days, final_validation_notes, issues = validate_itinerary(days, request, flights)

    attempts = 0
    while issues and attempts < MAX_ITINERARY_CORRECTIONS:
        attempts += 1
        try:
            result = await _invoke_itinerary_agent(
                agent, _correction_prompt(state, days, issues)
            )
        except Exception as exc:
            model_notes.append(f"Itinerary correction attempt failed: {exc}")
            break
        corrected = result.get("structured_response")
        if not isinstance(corrected, ItineraryResponse):
            model_notes.append("Itinerary correction returned no structured result.")
            break
        model_notes = list(corrected.notes)
        days, coordinate_notes, route_notes = await _prepare_itinerary(
            corrected.days, places
        )
        days, final_validation_notes, issues = validate_itinerary(
            days, request, flights
        )

    # Only the final validation pass describes the itinerary moving into
    # finalization; intermediate passes must not leak into user-facing notes.
    scheduler_notes: list[str] = [*selection_notes, *final_validation_notes]

    if issues:
        scheduler_notes.extend(
            f"Unresolved itinerary issue: {issue}" for issue in issues
        )

    activities_before = sum(len(day.activities) for day in days)
    days, fallback_notes = finalize_itinerary(days, request, flights)
    scheduler_notes.extend(fallback_notes)

    # Finalization can drop activities, which invalidates the legs around them.
    # Only recalculate when the itinerary actually changed, so route requests are
    # never duplicated for an unchanged plan; either way the route notes describe
    # the finalized itinerary.
    if sum(len(day.activities) for day in days) != activities_before:
        days, route_notes = await _apply_routes(days)

    scheduler_notes.extend(coordinate_notes)
    scheduler_notes.extend(route_notes)

    # Route status is reported deterministically by ``_apply_routes``; drop any
    # model-authored claim about routes or distances so the two cannot disagree.
    notes = [note for note in model_notes if not _is_route_status_note(note)]
    notes.extend(scheduler_notes)
    notes = _dedupe_notes(notes)

    return {
        "status": "planning",
        "itinerary": days,
        "notes": notes,
    }


def _estimate_total_cost(state: TravelState) -> Decimal | None:
    """Selected flight plus selected hotel total, only in one known currency.

    Uses the combination chosen by the post-research selection step rather than
    the cheapest available options. Returns ``None`` when either selected option
    or its price is missing, or when the two prices are not both in the requested
    currency, so incomparable amounts are never added together.
    """
    currency = state["request"].currency
    flight = state.get("selected_flight")
    hotel = state.get("selected_hotel")
    if flight is None or hotel is None or hotel.price_total is None:
        return None
    if flight.currency != currency or hotel.currency != currency:
        return None
    return flight.price + hotel.price_total


def _cost_unavailable_note(state: TravelState) -> str:
    """Explain why no total trip cost could be computed."""
    currency = state["request"].currency
    flights = state.get("flight_options", [])
    hotels = state.get("hotel_options", [])
    if flights and hotels:
        flight_currencies = {option.currency for option in flights}
        hotel_currencies = {
            hotel.currency for hotel in hotels if hotel.currency is not None
        }
        if flight_currencies != {currency} or hotel_currencies != {currency}:
            return (
                "Estimated total cost is unavailable because flight and hotel "
                f"prices are not all in the requested currency ({currency}); no "
                "currency conversion is available, so prices are shown in their "
                "own currencies and never added together."
            )
    return (
        "Estimated total cost is unavailable: it requires at least one flight "
        "and one hotel priced in the requested currency."
    )


def _missing_data_notes(state: TravelState) -> list[str]:
    notes: list[str] = []
    if not state.get("flight_options"):
        notes.append("No flight options are available for this plan.")
    if not state.get("hotel_options"):
        notes.append("No hotel options are available for this plan.")
    if not state.get("places"):
        notes.append("No attractions or restaurants are available for this plan.")
    if not state.get("itinerary"):
        notes.append("No day-by-day itinerary could be generated.")
    return notes


@dataclass(frozen=True)
class PlanQuality:
    """Deterministic quality assessment of a final TravelPlan (diagnostic only)."""

    warnings: list[str]
    status: str


_PLACE_CATEGORY_PREFIXES = ("tourism", "entertainment", "catering")


def _is_place_category(category: str) -> bool:
    return category.lower().startswith(_PLACE_CATEGORY_PREFIXES)


def _categories_compatible(first: str, second: str) -> bool:
    a, b = first.lower(), second.lower()
    return a == b or a.startswith(b + ".") or b.startswith(a + ".")


def _trip_dates(request: TravelRequest) -> list[date]:
    days: list[date] = []
    current = request.departure_date
    while current <= request.return_date:
        days.append(current)
        current = current + timedelta(days=1)
    return days


def _schedule_quality_warnings(plan: TravelPlan) -> list[str]:
    """Report activities with invalid times or out-of-order days (no overlaps)."""
    warnings: list[str] = []
    for day in plan.itinerary:
        previous_start: int | None = None
        for activity in day.activities:
            start = _start_minutes(activity)
            end = _end_minutes(activity)
            if start is None or end is None:
                warnings.append(
                    f"Activity '{activity.name}' on {day.date} has no valid "
                    "start and end time."
                )
                continue
            if previous_start is not None and start < previous_start:
                warnings.append(
                    f"Activities on {day.date} are not in chronological order."
                )
                break
            previous_start = start
    return warnings


def _route_quality_warnings(plan: TravelPlan) -> list[str]:
    """Report incomplete walking-route coverage once for the whole plan."""
    incomplete: list[str] = []
    for day in plan.itinerary:
        routed, expected, _ = _day_route_coverage(day)
        if expected and routed < expected:
            incomplete.append(f"{day.date} ({routed}/{expected})")
    if not incomplete:
        return []
    return [
        "Walking-route coverage is incomplete for "
        f"{len(incomplete)} day(s): {', '.join(incomplete)}."
    ]


def _identity_quality_warnings(plan: TravelPlan) -> list[str]:
    """Report only confident identity conflicts, never ambiguous ones.

    An activity is flagged only when its normalized name matches a researched
    place but the categories disagree. Unmatched names are treated as ambiguous
    (never flagged), and hotels/transport and other non-place activities are
    ignored.
    """
    if not plan.places:
        return []
    by_name: dict[str, Place] = {}
    for place in plan.places:
        by_name.setdefault(normalize_name(place.name), place)
    warnings: list[str] = []
    seen: set[tuple[str, date]] = set()
    for day in plan.itinerary:
        for activity in day.activities:
            if not _is_place_category(activity.category):
                continue
            match = by_name.get(_activity_match_key(activity.name))
            if match is None:
                match = by_name.get(normalize_name(activity.name))
            if match is None or _categories_compatible(
                activity.category, match.category
            ):
                continue
            key = (activity.name, day.date)
            if key in seen:
                continue
            seen.add(key)
            warnings.append(
                f"Activity '{activity.name}' on {day.date} has category "
                f"'{activity.category}' but the researched place is "
                f"'{match.category}'."
            )
    return warnings


def _distribution_quality_warnings(plan: TravelPlan) -> list[str]:
    """Report empty usable days, respecting arrival/departure constraints.

    Arrival and departure days are legitimately light, so only intermediate days
    are checked, and no fixed minimum number of activities is imposed.
    """
    request = plan.request
    usable = {
        day
        for day in _trip_dates(request)
        if day != request.departure_date and day != request.return_date
    }
    warnings: list[str] = []
    for day in plan.itinerary:
        if day.date in usable and not day.activities:
            warnings.append(f"No activities were planned for {day.date}.")
    return warnings


def _assess_plan_quality(plan: TravelPlan) -> PlanQuality:
    """Run the deterministic quality checks against the finalized plan."""
    warnings = [
        *_schedule_quality_warnings(plan),
        *_route_quality_warnings(plan),
        *_identity_quality_warnings(plan),
        *_distribution_quality_warnings(plan),
    ]
    warnings = _dedupe_notes(warnings)
    return PlanQuality(warnings=warnings, status="warnings" if warnings else "ok")


def _is_missing_flight_note(note: str) -> bool:
    """Return True for notes stating that no flights were found/available."""
    text = note.lower()
    return "flight" in text and "no flight" in text


def _collapse_missing_flight_notes(notes: list[str]) -> list[str]:
    """Keep only the first missing-flight note, preserving order and wording.

    Distinct routes/dates detail in the first note is preserved; later notes
    that repeat the same missing-flight condition are dropped. Order of all
    other notes is unchanged.
    """
    collapsed: list[str] = []
    seen_missing_flight = False
    for note in notes:
        if _is_missing_flight_note(note):
            if seen_missing_flight:
                continue
            seen_missing_flight = True
        collapsed.append(note)
    return collapsed


def _plan_has_calculated_routes(plan: TravelPlan) -> bool:
    return any(
        activity.travel_distance_km is not None
        or activity.travel_duration_minutes is not None
        for day in plan.itinerary
        for activity in day.activities
    )


def _claims_no_travel_calculated(note: str) -> bool:
    """Return True for notes claiming no travel distances/durations were computed."""
    text = note.lower()
    negative = "no " in text or "not " in text or "could not" in text
    subject = (
        "duration" in text
        or "distance" in text
        or "travel time" in text
        or "walking time" in text
    )
    action = (
        "calculated" in text
        or "computed" in text
        or "available" in text
        or "determined" in text
        or "provided" in text
    )
    return negative and subject and action


def _drop_contradictory_route_claims(notes: list[str], plan: TravelPlan) -> list[str]:
    """Drop model claims that no travel was calculated when routes actually exist.

    The check is conditional on the final plan data: a plan with calculated
    routes must never claim that no distances or durations were calculated. When
    no routes were calculated the claim is accurate and is kept.
    """
    if not _plan_has_calculated_routes(plan):
        return list(notes)
    return [note for note in notes if not _claims_no_travel_calculated(note)]


def build_travel_plan(state: TravelState) -> TravelPlan:
    """Assemble a TravelPlan from the current state without inventing data.

    A deterministic quality assessment runs once against the assembled plan and
    its warnings are appended to the notes. Redundant or contradictory notes are
    reconciled deterministically against the final plan. Nothing in the plan is
    modified, reordered or removed.
    """
    request = state["request"]
    cost = _estimate_total_cost(state)
    hotel_options = _selected_first(
        list(state.get("hotel_options", [])), state.get("selected_hotel")
    )
    weather = state.get("weather")
    centre = (weather.latitude, weather.longitude) if weather is not None else None
    # Categorise every returned hotel (over-budget, unpriced and other-currency
    # included) against the remaining budget after the selected flight; the
    # budget guides the category, it never removes an option. Each category is
    # capped for display, always keeping the selected/recommended hotel visible.
    ai_recommended = state.get("selected_hotel")
    keep_visible = [ai_recommended] if ai_recommended is not None else []
    hotel_categories = categorize_hotels(
        hotel_options,
        request,
        places=state.get("places"),
        city_centre=centre,
        reference_budget=_remaining_hotel_budget(state.get("selected_flight"), request),
        limit=MAX_HOTELS_PER_CATEGORY,
        must_include=keep_visible,
    )
    notes = [*state.get("notes", []), *_missing_data_notes(state)]
    if cost is None:
        notes.append(_cost_unavailable_note(state))
    plan = TravelPlan(
        request=request,
        flight_options=_selected_first(
            list(state.get("flight_options", [])), state.get("selected_flight")
        ),
        hotel_options=hotel_options,
        hotel_categories=hotel_categories,
        weather=weather,
        places=list(state.get("places", [])),
        itinerary=list(state.get("itinerary", [])),
        estimated_total_cost=cost,
        currency=request.currency,
        selected_flight=state.get("selected_flight"),
        selected_hotel=state.get("selected_hotel"),
        ai_recommended_hotel=ai_recommended,
        notes=notes,
    )
    quality = _assess_plan_quality(plan)
    notes = [*notes, *quality.warnings]
    notes = _collapse_missing_flight_notes(notes)
    notes = _drop_contradictory_route_claims(notes, plan)
    notes = _dedupe_notes(notes)
    return plan.model_copy(update={"notes": notes})


def reselect_hotel(plan: TravelPlan, hotel_id: str) -> TravelPlan | None:
    """Return a copy of ``plan`` with the hotel matching ``hotel_id`` selected.

    Reorders ``hotel_options`` so the chosen hotel is first, rebuilds
    ``hotel_categories`` (chosen hotel first within its category) and recomputes
    ``estimated_total_cost`` and the budget-overrun note from the new selection.
    Returns ``None`` when no saved hotel carries ``hotel_id``. Pure and offline:
    no workflow run, no external calls, flight selection untouched.
    """
    selected = next(
        (hotel for hotel in plan.hotel_options if hotel.id == hotel_id), None
    )
    if selected is None:
        return None

    request = plan.request
    hotel_options = _selected_first(list(plan.hotel_options), selected)
    weather = plan.weather
    centre = (weather.latitude, weather.longitude) if weather is not None else None
    # Keep the newly selected hotel and the original AI recommendation visible in
    # their categories; the recommendation itself is preserved untouched so the
    # "AI Recommended" badge does not move with the selection.
    keep_visible = [
        hotel for hotel in (selected, plan.ai_recommended_hotel) if hotel is not None
    ]
    hotel_categories = categorize_hotels(
        hotel_options,
        request,
        places=plan.places,
        city_centre=centre,
        reference_budget=_remaining_hotel_budget(plan.selected_flight, request),
        limit=MAX_HOTELS_PER_CATEGORY,
        must_include=keep_visible,
    )
    for category, hotels in hotel_categories.items():
        hotel_categories[category] = _selected_first(hotels, selected)

    cost = _estimate_total_cost(
        {
            "request": request,
            "selected_flight": plan.selected_flight,
            "selected_hotel": selected,
        }
    )
    notes = [note for note in plan.notes if not note.startswith(_OVERRUN_NOTE_PREFIX)]
    overrun = _budget_overrun_note(plan.selected_flight, selected, request)
    if overrun is not None:
        notes.append(overrun)

    return plan.model_copy(
        update={
            "hotel_options": hotel_options,
            "hotel_categories": hotel_categories,
            "estimated_total_cost": cost,
            "selected_hotel": selected,
            "notes": notes,
        }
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
    return {"final_plan": build_travel_plan(state), "status": "completed"}


def _escape(text: str) -> str:
    """Escape text for Telegram's HTML parse mode."""
    return html.escape(text, quote=False)


def _travel_note(activity: ItineraryActivity) -> str:
    """Render the walk leg to this activity, or an empty string when unknown.

    ``None`` means the leg was not calculated and is omitted; a zero value is a
    valid calculated leg and is shown as ``0``.
    """
    parts: list[str] = []
    if activity.travel_duration_minutes is not None:
        parts.append(f"{activity.travel_duration_minutes} min")
    if activity.travel_distance_km is not None:
        parts.append(f"{activity.travel_distance_km:.1f} km")
    if not parts:
        return ""
    return "↳ " + " · ".join(parts) + " walk"


def _day_walking_total(day: ItineraryDay) -> tuple[float, int] | None:
    """Return the day's total walking distance and duration, or ``None``.

    Route data lives on activities from index 1 onward, so a day with fewer than
    two activities has no legs. The total is returned only when every leg has
    both a distance and a duration; ``None`` is never treated as zero, and a
    partial sum is never reported as complete.
    """
    activities = day.activities
    if len(activities) < 2:
        return None
    total_distance = 0.0
    total_duration = 0
    for activity in activities[1:]:
        if (
            activity.travel_distance_km is None
            or activity.travel_duration_minutes is None
        ):
            return None
        total_distance += activity.travel_distance_km
        total_duration += activity.travel_duration_minutes
    return total_distance, total_duration


def _transition_gap_reason(
    previous: ItineraryActivity, arriving: ItineraryActivity
) -> str:
    """Explain why a leg has no route, using data already present.

    A leg is unrouted when either endpoint has no coordinates, when its
    coordinates are not Geoapify-verified (route calculation is intentionally
    skipped), or, with both endpoints verified and located, when the arriving
    activity carries no calculated route. When no cause can be established the
    neutral ``route data unavailable`` is used.
    """
    located = (
        previous.latitude is not None
        and previous.longitude is not None
        and arriving.latitude is not None
        and arriving.longitude is not None
    )
    if not located:
        return "missing coordinates"
    if not (previous.coordinates_verified and arriving.coordinates_verified):
        return "unverified coordinates"
    return "route data unavailable"


def _day_route_coverage(day: ItineraryDay) -> tuple[int, int, list[str]]:
    """Return ``(routed, expected, missing)`` route coverage for a day.

    ``expected`` is the number of transitions between consecutive activities
    (``len(activities) - 1``; zero for days with fewer than two activities).
    ``routed`` counts transitions whose arriving activity has both a distance
    and a duration — a zero value counts as covered; only ``None`` is missing.
    ``missing`` describes each unrouted transition by activity name and reason.
    """
    activities = day.activities
    expected = max(len(activities) - 1, 0)
    if expected == 0:
        return 0, 0, []

    routed = 0
    missing: list[str] = []
    for previous, arriving in zip(activities, activities[1:], strict=False):
        if (
            arriving.travel_distance_km is not None
            and arriving.travel_duration_minutes is not None
        ):
            routed += 1
            continue
        reason = _transition_gap_reason(previous, arriving)
        missing.append(f'"{arriving.name}" (from "{previous.name}": {reason})')
    return routed, expected, missing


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


def _trip_weather_days(plan: TravelPlan) -> list[DailyWeather]:
    """Return forecast days that fall within the trip dates."""
    weather = plan.weather
    if weather is None:
        return []
    request = plan.request
    return [
        day
        for day in weather.days
        if request.departure_date <= day.date <= request.return_date
    ]


def _weather_line(day: DailyWeather) -> str:
    """Render one forecast day using only the values that are present.

    The provider's raw icon identifier is never shown as a weather description;
    only the labelled numeric fields are rendered. Missing values are omitted.
    """
    parts: list[str] = []
    if day.temperature_min is not None and day.temperature_max is not None:
        parts.append(f"{day.temperature_min:.0f} to {day.temperature_max:.0f} °C")
    elif day.temperature_max is not None:
        parts.append(f"up to {day.temperature_max:.0f} °C")
    elif day.temperature_min is not None:
        parts.append(f"down to {day.temperature_min:.0f} °C")
    if day.precipitation_probability is not None:
        parts.append(f"{day.precipitation_probability:.0f}% precipitation")
    if day.precipitation_intensity is not None:
        parts.append(f"{day.precipitation_intensity:.1f} mm/h")
    if day.wind_speed_max is not None:
        parts.append(f"wind {day.wind_speed_max:.0f} km/h")
    detail = ", ".join(parts)
    return f"- {day.date}: {detail}" if detail else f"- {day.date}"


def _flight_line(option: FlightOption) -> str:
    """Render the outbound direction of a flight option (price once)."""
    number = option.flight_number or ""
    stops = "direct" if option.stops == 0 else f"{option.stops} stop(s)"
    price = (
        f"{option.price} {option.currency}"
        if option.currency is not None
        else f"{option.price} (currency unavailable)"
    )
    return (
        f"- Outbound: {_escape(option.airline)} {_escape(number)} "
        f"{_escape(option.departure_airport)} -> "
        f"{_escape(option.arrival_airport)} "
        f"{option.departure_at:%Y-%m-%d %H:%M} -> "
        f"{option.arrival_at:%Y-%m-%d %H:%M} "
        f"({price}, {stops})"
    )


def _return_flight_line(option: FlightOption) -> str:
    """Render the return direction of a flight option when present."""
    parts = ["  Return:"]
    airline = option.return_airline or option.airline
    number = option.return_flight_number or ""
    parts.append(f" {_escape(airline)} {_escape(number)}")
    if option.return_departure_airport and option.return_arrival_airport:
        parts.append(
            f" {_escape(option.return_departure_airport)} -> "
            f"{_escape(option.return_arrival_airport)}"
        )
    if option.return_departure_at is not None:
        parts.append(f" {option.return_departure_at:%Y-%m-%d %H:%M}")
        if option.return_arrival_at is not None:
            parts.append(f" -> {option.return_arrival_at:%Y-%m-%d %H:%M}")
    details: list[str] = []
    if option.return_duration_minutes is not None:
        details.append(f"{option.return_duration_minutes} min")
    if option.return_stops is not None:
        details.append(
            "direct" if option.return_stops == 0 else f"{option.return_stops} stop(s)"
        )
    if details:
        parts.append(f" ({', '.join(details)})")
    return "".join(parts)


def _stay_nights(request: TravelRequest) -> int:
    """Return the number of nights from the trip departure and return dates."""
    return (request.return_date - request.departure_date).days


def _night_label(nights: int) -> str:
    return f"{nights} night" if nights == 1 else f"{nights} nights"


def _adults_label(adults: int) -> str:
    return f"{adults} adult" if adults == 1 else f"{adults} adults"


def _cost_breakdown_lines(plan: TravelPlan) -> list[str]:
    """Render the selected flight + selected hotel cost breakdown.

    The flight price is the whole-itinerary (round-trip) price returned by the
    provider and is used as-is. The total is ``plan.estimated_total_cost`` and is
    never re-summed here, so the displayed total always matches the breakdown.
    """
    flight = plan.selected_flight
    hotel = plan.selected_hotel
    if flight is None and hotel is None:
        return []

    request = plan.request
    currency = plan.currency
    round_trip = request.return_date > request.departure_date
    label = "Round-trip flights" if round_trip else "Flights"
    flight_label = f"{label} ({_adults_label(request.adults)})"

    if flight is None:
        flight_line = f"- {flight_label}: unavailable"
    elif flight.currency != currency:
        flight_line = f"- {flight_label}: unavailable (currency mismatch)"
    else:
        flight_line = f"- {flight_label}: {flight.price} {currency}"

    nights = _night_label(_stay_nights(request))
    if hotel is None:
        hotel_line = "- Hotel: unavailable"
    elif hotel.price_total is None:
        hotel_line = f"- Hotel: {_escape(hotel.name)} — price unavailable ({nights})"
    elif hotel.currency != currency:
        hotel_line = f"- Hotel: {_escape(hotel.name)} — unavailable (currency mismatch)"
    else:
        hotel_line = (
            f"- Hotel: {_escape(hotel.name)} — {hotel.price_total} {currency} "
            f"({nights})"
        )

    if plan.estimated_total_cost is not None:
        total_line = f"- Total: {plan.estimated_total_cost} {currency}"
    else:
        total_line = "- Total: unavailable"
    return [flight_line, hotel_line, total_line]


def _selected_hotel_lines(plan: TravelPlan) -> list[str]:
    """Render the stay details for the hotel used in the cost estimate."""
    hotel = plan.selected_hotel
    if hotel is None:
        return []
    request = plan.request
    nights = _night_label(_stay_nights(request))
    price = (
        f"{hotel.price_total} {hotel.currency}"
        if hotel.price_total is not None and hotel.currency is not None
        else "price unavailable"
    )
    return [
        f"Selected hotel: {_escape(hotel.name)}",
        f"Check-in: {request.departure_date}",
        f"Check-out: {request.return_date}",
        f"Duration: {nights}",
        f"Price: {price}",
    ]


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
        any_return = False
        for option in plan.flight_options:
            lines.append(_flight_line(option))
            if option.has_return:
                any_return = True
                lines.append(_return_flight_line(option))
        if plan.request.return_date > plan.request.departure_date and not any_return:
            lines.append("  Return flight details are unavailable.")

    if plan.hotel_options:
        lines.append("Hotels:")
        for hotel in plan.hotel_options:
            line = _hotel_line(hotel)
            if hotel is plan.selected_hotel:
                line += "  [Selected for cost estimate]"
            lines.append(line)

    weather_days = _trip_weather_days(plan)
    if weather_days:
        lines.append("Weather:")
        lines.extend(_weather_line(day) for day in weather_days)

    if plan.itinerary:
        lines.append("Itinerary:")
        for day in plan.itinerary:
            lines.append(f"- {day.date}: {_escape(day.title)}")
            for activity in day.activities:
                when = f"{_escape(activity.time)} " if activity.time else ""
                lines.append(
                    f"    {when}{_escape(activity.name)} ({_escape(activity.category)})"
                )
                travel = _travel_note(activity)
                if travel:
                    lines.append(f"      {_escape(travel)}")
            total = _day_walking_total(day)
            if total is not None:
                lines.append(f"  Walking total: {total[0]:.1f} km · {total[1]} min")
            routed, expected, missing = _day_route_coverage(day)
            if expected:
                coverage = f"  Routed {routed} of {expected} transitions"
                if missing:
                    coverage += "; unrouted: " + ", ".join(missing)
                lines.append(_escape(coverage))

    if plan.estimated_total_cost is not None:
        lines.append(
            f"Estimated total cost: {plan.estimated_total_cost} {plan.currency}"
        )
        lines.append("")

    breakdown = _cost_breakdown_lines(plan)
    if breakdown:
        if plan.estimated_total_cost is not None:
            lines.append("Cost breakdown:")
        else:
            lines.append("")
            lines.append("Cost breakdown:")
        lines.extend(breakdown)

    selected_hotel = _selected_hotel_lines(plan)
    if selected_hotel:
        lines.append("")
        lines.extend(selected_hotel)

    if plan.notes:
        lines.append("Notes:")
        lines.extend(f"- {_escape(note)}" for note in plan.notes)

    return "\n".join(lines)


def _notification_server_params() -> StdioServerParameters:
    settings = get_settings()
    return StdioServerParameters(
        command="uv",
        args=[
            "run",
            "--no-sync",
            "--project",
            str(PROJECT_ROOT),
            "python",
            "-m",
            NOTIFICATION_SERVER_MODULE,
        ],
        env=server_env(
            {
                "PYTHONPATH": str(PROJECT_ROOT / "src"),
                "TELEGRAM_BOT_TOKEN": settings.telegram_bot_token,
            }
        ),
    )


async def send_plan_notification(text: str, chat_id: str) -> None:
    """Send plan text to ``chat_id`` through the Travel Notification MCP server."""
    async with MCPClient(_notification_server_params()) as client:
        await client.call_tool("send_travel_plan", {"text": text, "chat_id": chat_id})


async def notify_user(state: TravelState) -> dict[str, Any]:
    """Deliver the completed plan, handling notification failure separately.

    The node runs at most once per workflow (``finalize_plan`` routes here only
    when a usable plan and a recipient exist), so notification is sent exactly
    once.
    """
    plan = state.get("final_plan")
    if plan is None:
        return {
            "status": "failed",
            "errors": ["No travel plan is available to notify."],
        }

    chat_id = state["request"].telegram_chat_id
    if not chat_id:
        # No recipient was supplied for this request: skip delivery entirely and
        # never fall back to the server-side configured chat ID.
        return {"status": "completed"}
    if not is_valid_telegram_chat_id(chat_id):
        # Defense in depth: the field is validated on the request, but a
        # malformed id must never be used as a notification target.
        return {
            "status": "completed",
            "errors": [
                "Telegram notification was skipped: the supplied chat id is invalid."
            ],
            "notes": [
                "The travel plan was produced but not delivered: the Telegram "
                "chat id is not valid."
            ],
        }

    try:
        await send_plan_notification(_format_plan(plan), chat_id)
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
