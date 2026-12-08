"""Hotel extraction, selection and ranking for the Travel Planner.

Pure-Python logic over the fields actually available from SerpApi Google
Hotels; no LLM and no extra API calls.
"""

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from travel_agent.places import normalize_name, tool_message_payload
from travel_agent.schemas import (
    HotelCategory,
    HotelOption,
    Place,
    TravelRequest,
    normalize_currency_code,
)

MAX_HOTELS = 12

# Budget tiers used when a remaining hotel budget is known. Each tier is capped
# so a reasonable set of options is returned (6 + 3 + 3 = at most 12 hotels).
MAX_HOTELS_WITHIN_BUDGET = 6
MAX_HOTELS_NEAR_BUDGET = 3
MAX_HOTELS_OVER_BUDGET = 3
# "Up to 30% above budget" boundary: a hotel is in the near tier when its total
# stay price is at most this multiple of the remaining budget.
NEAR_BUDGET_MULTIPLIER = Decimal("1.30")

BUDGET_TIER_WITHIN = "within_budget"
BUDGET_TIER_NEAR = "near_budget"
BUDGET_TIER_OVER = "over_budget"
BUDGET_TIER_ORDER = (BUDGET_TIER_WITHIN, BUDGET_TIER_NEAR, BUDGET_TIER_OVER)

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

# Hotel presentation categories. A hotel's position blends its quality (location,
# rating, reviews, class, preferences) with its price position, so a hotel is
# never categorised ``Premium`` merely for exceeding the budget: its quality still
# has to justify it. Weights and thresholds are documented and deterministic.
HOTEL_CATEGORY_ORDER: tuple[HotelCategory, ...] = ("Budget", "Comfort", "Premium")
_CATEGORY_QUALITY_WEIGHT = 0.65
_CATEGORY_PRICE_WEIGHT = 0.35
_CATEGORY_PREMIUM_THRESHOLD = 0.62
_CATEGORY_COMFORT_THRESHOLD = 0.38
# Above the reference budget, price position saturates at +50% over budget.
_CATEGORY_OVER_BUDGET_SATURATION = Decimal("0.5")

# Presentation cap for each hotel category. The full set is always kept in
# ``hotel_options``; this only limits how many are grouped for display, so a
# long category never overwhelms the response.
MAX_HOTELS_PER_CATEGORY = 5

# Only unambiguous symbols are mapped here. ``$`` is deliberately excluded
# because it is shared by USD, CAD, AUD, NZD, HKD, SGD and others, so a bare
# ``$`` must never be read as USD without stronger evidence.
_UNAMBIGUOUS_SYMBOLS: dict[str, str] = {
    "€": "EUR",
    "£": "GBP",
    "₽": "RUB",
    "zł": "PLN",
}
_CODE_IN_TEXT_RE = re.compile(r"(?<![A-Z])([A-Z]{3})(?![A-Z])")
_NUMBER_RE = re.compile(r"[0-9][0-9,.\s]*[0-9]|[0-9]")

# Hotel photo URLs. SerpApi exposes hotel photos as ``images`` entries that may
# be objects (with ``original_image`` / ``thumbnail``) or plain strings; a value
# is only kept when it is an absolute http(s) URL, so a relative path or an
# unrelated field is never mistaken for a usable image.
_IMAGE_URL_RE = re.compile(r"^https?://", re.IGNORECASE)
_IMAGE_KEYS = ("original_image", "thumbnail", "image")


def _image_urls(prop: dict[str, Any]) -> list[str]:
    """Extract verified hotel image URLs from a raw SerpApi property.

    Only absolute ``http(s)`` URLs are returned, in provider order and without
    duplicates. The provider's exact photo shape is not assumed: each entry may
    be a URL string or a mapping carrying the URL under one of the known keys.
    Unknown or missing shapes yield no images (never a guessed URL).
    """
    raw = prop.get("images")
    if not isinstance(raw, list):
        return []
    urls: list[str] = []
    for item in raw:
        candidates: list[Any] = []
        if isinstance(item, str):
            candidates.append(item)
        elif isinstance(item, dict):
            candidates.extend(item.get(key) for key in _IMAGE_KEYS)
        for value in candidates:
            if isinstance(value, str) and _IMAGE_URL_RE.match(value.strip()):
                url = value.strip()
                if url not in urls:
                    urls.append(url)
    return urls


def parse_price(text: str | None) -> tuple[Decimal, str | None] | None:
    """Parse a SerpApi price string such as ``"$1,234"`` into amount + currency.

    The currency is returned only when it is unambiguous: an explicit
    three-letter code in the text or a symbol unique to one currency. The
    ambiguous ``$`` symbol yields ``None`` so the caller can resolve it from
    better evidence (an explicit code or a confirmed requested currency).
    """
    if not text:
        return None
    match = _NUMBER_RE.search(text)
    if match is None:
        return None
    try:
        amount = Decimal(match.group(0).replace(",", "").replace(" ", ""))
    except InvalidOperation:
        return None
    for symbol, code in _UNAMBIGUOUS_SYMBOLS.items():
        if symbol in text:
            return amount, code
    code_match = _CODE_IN_TEXT_RE.search(text)
    if code_match is not None:
        return amount, code_match.group(1)
    return amount, None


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


def _price_currency(prop: dict[str, Any]) -> str | None:
    """Return an explicit currency code attached to the hotel's price data.

    When present it is authoritative and takes precedence over symbols. Checked
    sources: the property itself and its ``total_rate`` / ``rate_per_night``
    price objects.

    Unlike the requested currency (validated against ``SUPPORTED_CURRENCIES``),
    a provider-reported code is accepted for any well-formed three-letter value:
    the provider is authoritative for the price it quotes, so a currency outside
    Google Travel's allowlist is preserved rather than dropped.
    """
    code = normalize_currency_code(prop.get("currency"))
    if code is not None:
        return code
    for key in ("total_rate", "rate_per_night"):
        value = prop.get(key)
        if isinstance(value, dict):
            code = normalize_currency_code(value.get("currency"))
            if code is not None:
                return code
    return None


def _resolved_currency(
    prop: dict[str, Any],
    total: tuple[Decimal, str | None] | None,
    nightly: tuple[Decimal, str | None] | None,
    default_currency: str | None,
) -> str | None:
    """Resolve the hotel currency by the documented detection priority.

    1. an explicit code in the price data; 2. the requested currency, passed as
    ``default_currency`` only when the provider response confirmed it was
    applied; 3. an unambiguous price symbol; 4. otherwise ``None``.
    """
    explicit = _price_currency(prop)
    if explicit is not None:
        return explicit
    if default_currency is not None:
        return default_currency
    for price in (total, nightly):
        if price is not None and price[1] is not None:
            return price[1]
    return None


def hotel_from_property(
    prop: dict[str, Any],
    *,
    check_in_date: date,
    check_out_date: date,
    default_currency: str | None = None,
) -> HotelOption | None:
    """Build a :class:`HotelOption` from a raw SerpApi property dict.

    Prices are parsed deterministically from ``rate_per_night`` / ``total_rate``
    strings. The currency is resolved from the price data, a confirmed requested
    currency (``default_currency``) or an unambiguous symbol, and left ``None``
    when it cannot be established reliably. Missing data is left unset rather
    than invented.
    """
    name = prop.get("name")
    if not isinstance(name, str) or not name.strip():
        return None

    coords = prop.get("gps_coordinates")
    latitude = coords.get("latitude") if isinstance(coords, dict) else None
    longitude = coords.get("longitude") if isinstance(coords, dict) else None

    total = parse_price(_price_text(prop.get("total_rate")))
    nightly = parse_price(_price_text(prop.get("rate_per_night")))
    currency = _resolved_currency(prop, total, nightly, default_currency)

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
        images=_image_urls(prop),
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


def hotel_quality_scores(
    hotels: list[HotelOption],
    request: TravelRequest,
    places: list[Place] | None = None,
    city_centre: tuple[float, float] | None = None,
) -> list[float]:
    """Quality score per hotel, aligned with ``hotels``; price is excluded.

    Combines proximity to the city centre and the researched places, rating,
    review count, hotel class and the user's preferences. Price is deliberately
    not part of it: the trip budget is a ceiling, so the cheapest option must
    never be favoured by quality scoring.
    """
    places_centroid = _places_centroid(places)
    preferences = request.hotel_preferences
    return [
        _CENTRE_WEIGHT * _proximity_score(hotel, city_centre)
        + _PLACES_WEIGHT * _proximity_score(hotel, places_centroid)
        + _RATING_WEIGHT * _rating_score(hotel)
        + _REVIEWS_WEIGHT * _reviews_score(hotel)
        + _CLASS_WEIGHT * _class_score(hotel)
        + _PREFERENCE_WEIGHT * _preference_score(hotel, preferences)
        for hotel in hotels
    ]


def _normalize_scores(scores: list[float]) -> list[float]:
    """Min-max normalise scores to 0..1; all-equal (or empty) become neutral 0.5."""
    if not scores:
        return []
    low, high = min(scores), max(scores)
    if high == low:
        return [_NEUTRAL] * len(scores)
    return [(score - low) / (high - low) for score in scores]


def _relative_price_position(
    hotel: HotelOption, bounds: dict[str, tuple[Decimal, Decimal]]
) -> float:
    """Price position within the hotel's own currency: cheapest 0, priciest 1.

    Hotels with no known price or currency are neutral (0.5): their price cannot
    be compared, so it neither promotes nor demotes them.
    """
    price = _nightly_price(hotel)
    if price is None or hotel.currency is None:
        return _NEUTRAL
    group = bounds.get(hotel.currency)
    if group is None:
        return _NEUTRAL
    low, high = group
    if high == low:
        return _NEUTRAL
    return float((price - low) / (high - low))


def _category_price_position(
    hotel: HotelOption,
    reference_budget: Decimal | None,
    currency: str,
    bounds: dict[str, tuple[Decimal, Decimal]],
) -> float:
    """Price position relative to the budget when comparable, else within currency.

    With a usable reference budget the hotel's total stay price is mapped so a
    free/very cheap stay sits near 0, a stay exactly at the budget sits at 0.5,
    and stays this far above the budget (or more) saturate at 1.0. Without a
    comparable budget the within-currency nightly position is used instead, so a
    different-currency or unpriced hotel is still categorised (neutrally).
    """
    if (
        reference_budget is not None
        and reference_budget > 0
        and hotel.currency == currency
        and hotel.price_total is not None
    ):
        ratio = hotel.price_total / reference_budget
        if ratio <= 1:
            return float(ratio) * _NEUTRAL
        over = (ratio - 1) / _CATEGORY_OVER_BUDGET_SATURATION
        return _NEUTRAL + _NEUTRAL * min(float(over), 1.0)
    return _relative_price_position(hotel, bounds)


def _cap_category(
    hotels: list[HotelOption], limit: int, must_keep: set[str]
) -> list[HotelOption]:
    """Limit a ranked category to ``limit`` hotels, keeping ranked order.

    The highest-ranked hotels are kept, but a hotel whose id is in ``must_keep``
    is never dropped: when one ranks below the cut it replaces the lowest-ranked
    hotel currently shown (that is not itself a must-keep), so the category still
    shows at most ``limit`` hotels.
    """
    if limit <= 0 or len(hotels) <= limit:
        return hotels
    shown = set(range(limit))
    for index in range(limit, len(hotels)):
        hotel = hotels[index]
        if hotel.id not in must_keep or any(
            hotels[slot].id == hotel.id for slot in shown
        ):
            continue
        droppable = sorted(
            (slot for slot in shown if hotels[slot].id not in must_keep),
            reverse=True,
        )
        if not droppable:
            break
        shown.discard(droppable[0])
        shown.add(index)
    return [hotels[index] for index in sorted(shown)]


def categorize_hotels(
    hotels: list[HotelOption],
    request: TravelRequest,
    places: list[Place] | None = None,
    city_centre: tuple[float, float] | None = None,
    reference_budget: Decimal | None = None,
    limit: int | None = None,
    must_include: Iterable[HotelOption] = (),
) -> dict[str, list[HotelOption]]:
    """Group hotels into ``Budget``, ``Comfort`` and ``Premium`` categories.

    Every hotel is categorised and kept: none are dropped for exceeding the
    budget or for having an unknown or different-currency price. A hotel's
    position blends its quality (location, rating, reviews, class, preferences)
    with its price position relative to ``reference_budget`` (or within its own
    currency when no budget is comparable), so an over-budget hotel is only
    ``Premium`` when its quality supports it. Hotels are ranked by quality within
    each category. All three categories are always present (possibly empty).

    When ``limit`` is set each category is capped to that many hotels, preserving
    the ranked order; a hotel in ``must_include`` (e.g. the selected and the
    AI-recommended hotel) is never capped out of its category, replacing the
    lowest-ranked shown hotel instead so the cap is still respected. The full,
    uncapped set stays in ``hotel_options``.
    """
    groups: dict[str, list[HotelOption]] = {
        category: [] for category in HOTEL_CATEGORY_ORDER
    }
    if not hotels:
        return groups

    quality = hotel_quality_scores(hotels, request, places, city_centre)
    normalized = _normalize_scores(quality)
    bounds = _price_bounds(hotels)

    entries: list[tuple[str, int, HotelOption, float]] = []
    for index, hotel in enumerate(hotels):
        price_position = _category_price_position(
            hotel, reference_budget, request.currency, bounds
        )
        position = (
            _CATEGORY_QUALITY_WEIGHT * normalized[index]
            + _CATEGORY_PRICE_WEIGHT * price_position
        )
        if normalized[index] > _NEUTRAL and position >= _CATEGORY_PREMIUM_THRESHOLD:
            category = "Premium"
        elif position >= _CATEGORY_COMFORT_THRESHOLD:
            category = "Comfort"
        else:
            category = "Budget"
        entries.append((category, index, hotel, quality[index]))

    must_keep = {hotel.id for hotel in must_include}
    for category in HOTEL_CATEGORY_ORDER:
        members = [entry for entry in entries if entry[0] == category]
        members.sort(key=lambda entry: (-entry[3], entry[1]))
        ranked = [entry[2] for entry in members]
        if limit is not None:
            ranked = _cap_category(ranked, limit, must_keep)
        groups[category] = ranked

    return groups


@dataclass(frozen=True)
class HotelExtraction:
    """Deterministically parsed hotels plus how the hotel search went."""

    hotels: list[HotelOption]
    status: str


def _hotel_dedupe_key(hotel: HotelOption) -> tuple[str, float | None, float | None]:
    """Stable duplicate key: normalized name plus rounded coordinates."""
    latitude = round(hotel.latitude, 4) if hotel.latitude is not None else None
    longitude = round(hotel.longitude, 4) if hotel.longitude is not None else None
    return (normalize_name(hotel.name), latitude, longitude)


def _better_duplicate(candidate: HotelOption, current: HotelOption) -> bool:
    """Return True when ``candidate`` should replace ``current`` for the same key.

    A priced record is preferred over an unpriced one, and the cheaper record is
    preferred when both are priced, so a duplicate that fits the budget is never
    dropped in favour of a more expensive copy.
    """
    if candidate.price_total is None:
        return False
    if current.price_total is None:
        return True
    return candidate.price_total < current.price_total


def dedupe_hotels(hotels: list[HotelOption]) -> list[HotelOption]:
    """Collapse duplicate hotel records, keeping the cheapest priced occurrence.

    Records are duplicates when they share the normalized name and rounded
    coordinates (see :func:`_hotel_dedupe_key`). Order follows the first
    occurrence of each key.
    """
    order: list[tuple[str, float | None, float | None]] = []
    best: dict[tuple[str, float | None, float | None], HotelOption] = {}
    for hotel in hotels:
        key = _hotel_dedupe_key(hotel)
        if key not in best:
            order.append(key)
            best[key] = hotel
        elif _better_duplicate(hotel, best[key]):
            best[key] = hotel
    return [best[key] for key in order]


def group_hotels_by_budget(
    hotels: list[HotelOption],
    budget: Decimal,
    currency: str,
) -> dict[str, list[HotelOption]]:
    """Group hotels into budget tiers, capping each tier and dropping empties.

    ``hotels`` must already be in preference order (best first). Only hotels
    whose total stay price is known and in ``currency`` are considered, so an
    amount in another currency or a missing total is never compared to the
    budget. Tiers are:

    * ``within_budget`` - total price at or below ``budget`` (up to 6);
    * ``near_budget`` - at most 30% above ``budget`` (up to 3);
    * ``over_budget`` - more than 30% above ``budget`` (up to 3).

    A hotel appears in at most one tier (duplicates across tiers are removed),
    and empty tiers are omitted from the returned mapping.
    """
    near_limit = budget * NEAR_BUDGET_MULTIPLIER
    caps = {
        BUDGET_TIER_WITHIN: MAX_HOTELS_WITHIN_BUDGET,
        BUDGET_TIER_NEAR: MAX_HOTELS_NEAR_BUDGET,
        BUDGET_TIER_OVER: MAX_HOTELS_OVER_BUDGET,
    }
    groups: dict[str, list[HotelOption]] = {tier: [] for tier in BUDGET_TIER_ORDER}
    seen: set[tuple[str, float | None, float | None]] = set()

    for hotel in dedupe_hotels(hotels):
        price = hotel.price_total
        if hotel.currency != currency or price is None:
            continue
        if price <= budget:
            tier = BUDGET_TIER_WITHIN
        elif price <= near_limit:
            tier = BUDGET_TIER_NEAR
        else:
            tier = BUDGET_TIER_OVER
        if len(groups[tier]) >= caps[tier]:
            continue
        key = _hotel_dedupe_key(hotel)
        if key in seen:
            continue
        seen.add(key)
        groups[tier].append(hotel)

    return {tier: groups[tier] for tier in BUDGET_TIER_ORDER if groups[tier]}


def flatten_budget_tiers(
    groups: dict[str, list[HotelOption]],
) -> list[HotelOption]:
    """Flatten budget tiers into one list, within-budget first, cap at 7."""
    ordered = [hotel for tier in BUDGET_TIER_ORDER for hotel in groups.get(tier, [])]
    return ordered[:MAX_HOTELS]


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
