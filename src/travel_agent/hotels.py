"""Hotel extraction, selection and ranking for the Travel Planner.

Pure-Python logic over the fields actually available from SerpApi Google
Hotels; no LLM and no extra API calls.
"""

import math
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from travel_agent.places import tool_message_payload
from travel_agent.schemas import HotelOption, Place, TravelRequest

MAX_HOTELS = 5

HOTEL_TOOL_NAMES = ("search_hotels", "travel-search_search_hotels")

STATUS_NOT_CALLED = "not_called"
STATUS_FAILED = "failed"
STATUS_NO_RESULTS = "no_results"
STATUS_AVAILABLE = "available"

# Scoring weights (documented; each factor is normalised to 0..1).
_PRICE_WEIGHT = 2.0  # nightly price, min-max normalised within a currency
_CENTRE_WEIGHT = 3.0  # proximity to the destination city centre
_PLACES_WEIGHT = 2.0  # proximity to the researched places
_RATING_WEIGHT = 2.0  # overall rating (0..5)
_REVIEWS_WEIGHT = 1.0  # number of reviews
_CLASS_WEIGHT = 1.0  # hotel class / star rating
_PREFERENCE_WEIGHT = 1.0  # user hotel preferences

_NEUTRAL = 0.5
_LOCATION_SCALE_KM = 5.0
_MAX_REVIEWS = 2000

_CURRENCY_SYMBOLS: dict[str, str] = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₽": "RUB",
    "zł": "PLN",
    "PLN": "PLN",
    "USD": "USD",
    "EUR": "EUR",
    "GBP": "GBP",
}
_NUMBER_RE = re.compile(r"[0-9][0-9,.\s]*[0-9]|[0-9]")


def parse_price(text: str | None) -> tuple[Decimal, str] | None:
    """Parse a SerpApi price string such as ``"$1,234"`` into amount + currency."""
    if not text:
        return None
    match = _NUMBER_RE.search(text)
    if match is None:
        return None
    try:
        amount = Decimal(match.group(0).replace(",", "").replace(" ", ""))
    except InvalidOperation:
        return None
    for symbol, code in _CURRENCY_SYMBOLS.items():
        if symbol in text:
            return amount, code
    return None


def _price_text(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        lowest = value.get("lowest")
        if isinstance(lowest, str):
            return lowest
    return None


def _booking_url(prop: dict[str, Any]) -> str | None:
    prices = prop.get("prices")
    if isinstance(prices, list):
        for entry in prices:
            if isinstance(entry, dict) and isinstance(entry.get("link"), str):
                return entry["link"]
    return None


def _clamp(value: Any, low: float, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return max(low, min(float(value), high))


def hotel_from_property(
    prop: dict[str, Any],
    *,
    check_in_date: date,
    check_out_date: date,
) -> HotelOption | None:
    """Build a :class:`HotelOption` from a raw SerpApi property dict.

    Prices are parsed deterministically from ``rate_per_night`` / ``total_rate``
    strings; the original currency is preserved and left ``None`` when the
    source does not state one. Missing data is left unset rather than invented.
    """
    name = prop.get("name")
    if not isinstance(name, str) or not name.strip():
        return None

    coords = prop.get("gps_coordinates")
    latitude = coords.get("latitude") if isinstance(coords, dict) else None
    longitude = coords.get("longitude") if isinstance(coords, dict) else None

    total = parse_price(_price_text(prop.get("total_rate")))
    nightly = parse_price(_price_text(prop.get("rate_per_night")))
    currency = None
    if total is not None:
        currency = total[1]
    elif nightly is not None:
        currency = nightly[1]

    amenities = prop.get("amenities")
    link = prop.get("link")

    return HotelOption(
        name=name.strip(),
        address=prop.get("address") if isinstance(prop.get("address"), str) else None,
        rating=_clamp(prop.get("overall_rating"), 0.0, 5.0),
        review_count=(
            int(prop["reviews"])
            if isinstance(prop.get("reviews"), (int, float))
            and not isinstance(prop.get("reviews"), bool)
            else None
        ),
        hotel_class=_clamp(prop.get("extracted_hotel_class"), 0.0, 5.0),
        price_total=total[0] if total is not None else None,
        price_per_night=nightly[0] if nightly is not None else None,
        currency=currency,
        check_in_date=check_in_date,
        check_out_date=check_out_date,
        amenities=[item for item in amenities or [] if isinstance(item, str)],
        website_url=link if isinstance(link, str) else None,
        booking_url=_booking_url(prop),
        latitude=latitude,
        longitude=longitude,
    )


def _nights(start: date, end: date) -> int:
    return (end - start).days


def _nightly_price(hotel: HotelOption) -> Decimal | None:
    if hotel.price_per_night is not None:
        return hotel.price_per_night
    if hotel.price_total is not None:
        nights = _nights(hotel.check_in_date, hotel.check_out_date)
        if nights > 0:
            return hotel.price_total / Decimal(nights)
    return None


def _price_bounds(hotels: list[HotelOption]) -> dict[str, tuple[Decimal, Decimal]]:
    """Min/max nightly price per currency, for min-max normalisation.

    Prices are grouped by their own currency, so different currencies are never
    compared and no conversion is performed.
    """
    groups: dict[str, list[Decimal]] = {}
    for hotel in hotels:
        price = _nightly_price(hotel)
        if price is not None and hotel.currency is not None:
            groups.setdefault(hotel.currency, []).append(price)
    return {currency: (min(prices), max(prices)) for currency, prices in groups.items()}


def _price_score(
    hotel: HotelOption, bounds: dict[str, tuple[Decimal, Decimal]]
) -> float:
    """Min-max price score: cheapest -> 1.0, most expensive -> 0.0.

    Hotels with an unknown price or currency get a neutral score. When every
    price in a currency group is equal, every hotel in that group scores 1.0.
    """
    price = _nightly_price(hotel)
    if price is None or hotel.currency is None:
        return _NEUTRAL
    low, high = bounds[hotel.currency]
    if high == low:
        return 1.0
    return float((high - price) / (high - low))


def _rating_score(hotel: HotelOption) -> float:
    if hotel.rating is None:
        return _NEUTRAL
    return max(0.0, min(hotel.rating / 5.0, 1.0))


def _reviews_score(hotel: HotelOption) -> float:
    if hotel.review_count is None:
        return _NEUTRAL
    return max(0.0, min(hotel.review_count / _MAX_REVIEWS, 1.0))


def _class_score(hotel: HotelOption) -> float:
    if hotel.hotel_class is None:
        return _NEUTRAL
    return max(0.0, min(hotel.hotel_class / 5.0, 1.0))


def _preference_score(hotel: HotelOption, preferences: list[str]) -> float:
    if not preferences:
        return _NEUTRAL
    haystack = " ".join([hotel.name, hotel.address or "", *hotel.amenities]).lower()
    return 1.0 if any(pref.lower() in haystack for pref in preferences) else 0.0


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * radius * math.asin(math.sqrt(a))


def _places_centroid(places: list[Place] | None) -> tuple[float, float] | None:
    if not places:
        return None
    return (
        sum(place.latitude for place in places) / len(places),
        sum(place.longitude for place in places) / len(places),
    )


def _proximity_score(
    hotel: HotelOption, reference: tuple[float, float] | None
) -> float:
    if reference is None or hotel.latitude is None or hotel.longitude is None:
        return _NEUTRAL
    distance = _haversine_km(hotel.latitude, hotel.longitude, *reference)
    return 1.0 / (1.0 + distance / _LOCATION_SCALE_KM)


def _score(
    hotel: HotelOption,
    bounds: dict[str, tuple[Decimal, Decimal]],
    centre: tuple[float, float] | None,
    places_centroid: tuple[float, float] | None,
    preferences: list[str],
) -> float:
    return (
        _PRICE_WEIGHT * _price_score(hotel, bounds)
        + _CENTRE_WEIGHT * _proximity_score(hotel, centre)
        + _PLACES_WEIGHT * _proximity_score(hotel, places_centroid)
        + _RATING_WEIGHT * _rating_score(hotel)
        + _REVIEWS_WEIGHT * _reviews_score(hotel)
        + _CLASS_WEIGHT * _class_score(hotel)
        + _PREFERENCE_WEIGHT * _preference_score(hotel, preferences)
    )


def rank_hotels(
    hotels: list[HotelOption],
    request: TravelRequest,
    places: list[Place] | None = None,
    city_centre: tuple[float, float] | None = None,
    limit: int = MAX_HOTELS,
) -> list[HotelOption]:
    """Return up to ``limit`` hotels ranked by fit for the request.

    The destination city centre is the primary location reference and the
    researched places are an additional signal. Missing data neutralises a
    factor instead of excluding the hotel; hotels are never dropped for missing
    optional fields.
    """
    if not hotels:
        return []

    bounds = _price_bounds(hotels)
    places_centroid = _places_centroid(places)
    preferences = request.hotel_preferences

    ranked = sorted(
        hotels,
        key=lambda hotel: _score(
            hotel, bounds, city_centre, places_centroid, preferences
        ),
        reverse=True,
    )
    return ranked[:limit]


@dataclass(frozen=True)
class HotelExtraction:
    """Deterministically parsed hotels plus how the hotel search went."""

    hotels: list[HotelOption]
    status: str


def _tool_call_index(messages: list[Any]) -> dict[str, str]:
    """Map ``tool_call_id`` to the tool name from assistant messages."""
    index: dict[str, str] = {}
    for message in messages:
        for call in getattr(message, "tool_calls", None) or []:
            if not isinstance(call, dict):
                continue
            call_id = call.get("id")
            name = call.get("name")
            if isinstance(call_id, str) and isinstance(name, str):
                index[call_id] = name
    return index


def extract_hotels(messages: list[Any]) -> HotelExtraction:
    """Parse hotels from the agent's tool messages and report the search status.

    Distinguishes a missing call (``not_called``), a tool failure (``failed``), a
    valid but empty result (``no_results``) and parsed hotels (``available``).
    """
    index = _tool_call_index(messages)
    saw_message = False
    saw_payload = False
    hotels: list[HotelOption] = []

    for message in messages:
        tool_name = getattr(message, "name", None)
        tool_call_id = getattr(message, "tool_call_id", None)
        if isinstance(tool_call_id, str) and tool_call_id in index:
            tool_name = index[tool_call_id]
        is_hotel_tool = tool_name in HOTEL_TOOL_NAMES

        if is_hotel_tool:
            saw_message = True
            if getattr(message, "status", None) == "error":
                saw_payload = True
                continue

        data = tool_message_payload(message)
        if not isinstance(data, dict):
            if is_hotel_tool:
                saw_payload = True
            continue
        records = data.get("hotels")
        if not isinstance(records, list):
            continue

        saw_payload = True
        parsed: list[HotelOption] = []
        for record in records:
            if not isinstance(record, dict):
                continue
            try:
                parsed.append(HotelOption.model_validate(record))
            except ValidationError:
                continue
        hotels = parsed

    if hotels:
        status = STATUS_AVAILABLE
    elif saw_payload:
        status = STATUS_NO_RESULTS
    elif saw_message or any(name in HOTEL_TOOL_NAMES for name in index.values()):
        status = STATUS_FAILED
    else:
        status = STATUS_NOT_CALLED

    return HotelExtraction(hotels=hotels, status=status)


def hotels_from_tool_messages(messages: list[Any]) -> list[HotelOption]:
    """Return only the parsed hotels (see :func:`extract_hotels`)."""
    return extract_hotels(messages).hotels
