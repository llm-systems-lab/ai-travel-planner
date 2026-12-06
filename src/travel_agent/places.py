"""Deterministic place extraction from Geoapify MCP tool messages.

Mirrors :mod:`travel_agent.hotels`: instead of trusting the LLM's structured
output for place names, coordinates and categories, the raw Geoapify
``FeatureCollection`` payloads returned by the Travel Discovery MCP tools are
parsed here. Only categories that Geoapify actually returned are ever assigned,
and the canonical category is chosen by semantic specificity rather than by the
search that happened to return the feature, so the same place is classified
consistently across search tools. No API or LLM calls are made.
"""

import json
import unicodedata
from dataclasses import dataclass
from typing import Any

from travel_agent.integrations.geoapify import (
    CULTURE_CATEGORY,
    MUSEUM_CATEGORY,
    SUPPORTED_CATEGORIES,
)
from travel_agent.schemas import CitySuggestion, Place, PlaceDetails

PLACE_SEARCH_TOOLS = ("search_places",)

# Number of places to aim for per trip day when sizing a destination search.
PLACES_PER_DAY = 5
MIN_PLACE_TARGET = 20
MAX_PLACE_TARGET = 100


def target_place_count(trip_days: int) -> int:
    """Return the target number of places to research for a ``trip_days`` trip.

    Aims for roughly 3-5 suitable places per day (see :data:`PLACES_PER_DAY`),
    bounded so a very short trip still gathers a useful pool and a very long trip
    does not request an unreasonable page. Raises nothing: non-positive day
    counts are treated as a single day.
    """
    days = max(trip_days, 1)
    return max(MIN_PLACE_TARGET, min(days * PLACES_PER_DAY, MAX_PLACE_TARGET))


# Outcome of scanning the agent's tool messages for place-search results.
STATUS_NOT_CALLED = "not_called"  # no place-search tool was invoked
STATUS_FAILED = "failed"  # place searches ran but returned no payload at all
STATUS_INVALID = "invalid"  # a payload was received but was unusable/unreadable
STATUS_VALID = "valid"  # at least one place was extracted

# Canonical category priority, most identity-defining first. ``entertainment.museum``
# describes a discrete venue type we deliberately model; the ``tourism`` sight and
# attraction parents and ``heritage`` are concrete visitor sites;
# ``catering.restaurant`` is frequently an ancillary tag (for example a museum
# cafe), so it is the weakest signal of a place's identity. Every category here is
# a supported search root.
_CATEGORY_PRIORITY = (
    MUSEUM_CATEGORY,
    "tourism.attraction",
    "tourism.sights",
    "heritage",
    CULTURE_CATEGORY,
    "catering.restaurant",
)

_STATUS_NOTES = {
    STATUS_NOT_CALLED: (
        "No place searches were performed; using the model's suggested places."
    ),
    STATUS_FAILED: (
        "Place searches failed and returned no payload; using the model's "
        "suggested places."
    ),
    STATUS_INVALID: (
        "Place search results could not be read; the model's suggested places "
        "were discarded."
    ),
}


@dataclass(frozen=True)
class PlaceExtraction:
    """Deterministic place results plus the status of the place-search attempt."""

    places: list[Place]
    status: str


def normalize_name(name: str) -> str:
    """Normalize a place name for matching: lowercase, collapsed whitespace."""
    return " ".join(name.split()).lower()


def allows_llm_fallback(status: str) -> bool:
    """Return True when the model's places may be trusted as a fallback.

    Only a genuinely unavailable search (not invoked, or failed) may fall back
    to the model's places. Successfully received but unusable results must not.
    """
    return status in (STATUS_NOT_CALLED, STATUS_FAILED)


def place_status_note(status: str) -> str | None:
    """Return a note describing a degraded place-research state, if any."""
    return _STATUS_NOTES.get(status)


def _load_json(content: Any) -> Any:
    """Parse a tool-message content value into a payload.

    Handles a plain dict, a JSON string, and the LangChain content-block list
    (``[{"type": "text", "text": "..."}]``) that the installed MCP adapter
    produces. Returns ``None`` when the value cannot be parsed.
    """
    if isinstance(content, dict):
        return content
    if isinstance(content, str):
        return _loads(content)
    if isinstance(content, list):
        texts = [
            block.get("text")
            for block in content
            if isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        ]
        if texts:
            return _loads("".join(texts))
    return None


def _loads(text: str) -> Any:
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def tool_message_payload(message: Any) -> Any:
    """Return the parsed payload carried by an MCP tool message.

    Content blocks are preferred; when they cannot be parsed the structured
    artifact (``MCPToolArtifact.structured_content``) is used instead.
    """
    payload = _load_json(getattr(message, "content", None))
    if payload is None:
        artifact = getattr(message, "artifact", None)
        if isinstance(artifact, dict):
            structured = artifact.get("structured_content")
            if structured is not None:
                return structured
    return payload


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _canonical_category(categories: list[str]) -> str | None:
    """Pick a category deterministically from the categories actually present.

    Categories are ordered by semantic specificity (see ``_CATEGORY_PRIORITY``):
    for each priority root the most specific matching category is chosen, then
    any other supported category, then the first category Geoapify returned. A
    category is never returned unless it is present in the feature, and the
    search that produced the feature never influences the choice.
    """
    present = [category for category in categories if category]
    if not present:
        return None
    for root in _CATEGORY_PRIORITY:
        if root in present:
            return root
        leaf = next(
            (category for category in present if category.startswith(root + ".")),
            None,
        )
        if leaf is not None:
            return leaf
    for category in present:
        if category in SUPPORTED_CATEGORIES:
            return category
    return present[0]


def _dedupe_key(properties: dict[str, Any], name: str, lat: float, lon: float) -> Any:
    place_id = properties.get("place_id")
    if isinstance(place_id, str) and place_id:
        return place_id
    return (normalize_name(name), round(lat, 6), round(lon, 6))


def _place_from_feature(feature: Any) -> tuple[Place | None, Any]:
    """Build a :class:`Place` from one Geoapify feature, or ``None`` if unusable."""
    properties = feature.get("properties") if isinstance(feature, dict) else None
    if not isinstance(properties, dict):
        return None, None

    name = properties.get("name")
    if not isinstance(name, str) or not name.strip():
        return None, None

    lat = _number(properties.get("lat"))
    lon = _number(properties.get("lon"))
    if lat is None or lon is None:
        return None, None

    raw_categories = properties.get("categories")
    categories = (
        [item for item in raw_categories if isinstance(item, str)]
        if isinstance(raw_categories, list)
        else []
    )
    category = _canonical_category(categories)
    if category is None:
        return None, None

    raw_place_id = properties.get("place_id")
    place_id = (
        raw_place_id.strip()
        if isinstance(raw_place_id, str) and raw_place_id.strip()
        else None
    )

    place = Place(
        name=name.strip(),
        category=category,
        latitude=lat,
        longitude=lon,
        source_categories=categories or None,
        coordinates_verified=True,
        place_id=place_id,
    )
    return place, _dedupe_key(properties, name.strip(), lat, lon)


def _as_string(value: Any) -> str | None:
    """Return a trimmed non-empty string, or ``None``."""
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return None


def _feature_properties(feature: Any) -> dict[str, Any] | None:
    """Return a Geoapify feature's ``properties`` mapping, if present."""
    properties = feature.get("properties") if isinstance(feature, dict) else None
    return properties if isinstance(properties, dict) else None


def _bounded_number(value: Any, minimum: float, maximum: float) -> float | None:
    """Return ``value`` as a float within ``[minimum, maximum]``, else ``None``."""
    number = _number(value)
    if number is None or not minimum <= number <= maximum:
        return None
    return number


def _address_from_properties(properties: dict[str, Any]) -> str | None:
    """Build one address line from the address fields Geoapify returned."""
    formatted = _as_string(properties.get("formatted"))
    if formatted:
        return formatted
    parts = [
        part
        for part in (
            _as_string(properties.get("address_line1")),
            _as_string(properties.get("address_line2")),
        )
        if part
    ]
    return ", ".join(parts) if parts else None


def _contact_value(properties: dict[str, Any], key: str) -> str | None:
    """Return a contact field directly or from the nested ``contact`` object."""
    direct = _as_string(properties.get(key))
    if direct:
        return direct
    contact = properties.get("contact")
    if isinstance(contact, dict):
        return _as_string(contact.get(key))
    return None


def place_details_from_response(data: Any, place_id: str) -> PlaceDetails | None:
    """Parse a Geoapify Place Details response into :class:`PlaceDetails`.

    Only fields Geoapify actually returned are populated; everything else stays
    ``None`` so the API can omit it. Returns ``None`` when the response carries no
    usable feature.
    """
    features = data.get("features") if isinstance(data, dict) else None
    if not isinstance(features, list) or not features:
        return None

    feature = features[0]
    properties = _feature_properties(feature)
    if properties is None:
        return None

    raw_categories = properties.get("categories")
    categories = (
        [item for item in raw_categories if isinstance(item, str)]
        if isinstance(raw_categories, list)
        else []
    )

    latitude = _bounded_number(properties.get("lat"), -90, 90)
    longitude = _bounded_number(properties.get("lon"), -180, 180)
    if latitude is None or longitude is None:
        geometry = feature.get("geometry") if isinstance(feature, dict) else None
        coordinates = (
            geometry.get("coordinates") if isinstance(geometry, dict) else None
        )
        if isinstance(coordinates, list) and len(coordinates) >= 2:
            if longitude is None:
                longitude = _bounded_number(coordinates[0], -180, 180)
            if latitude is None:
                latitude = _bounded_number(coordinates[1], -90, 90)

    return PlaceDetails(
        place_id=_as_string(properties.get("place_id")) or place_id,
        name=_as_string(properties.get("name")),
        category=_canonical_category(categories) if categories else None,
        address=_address_from_properties(properties),
        description=_as_string(properties.get("description")),
        latitude=latitude,
        longitude=longitude,
        rating=_bounded_number(properties.get("rating"), 0, 5),
        website=_as_string(properties.get("website")),
        opening_hours=_as_string(properties.get("opening_hours")),
        phone=_contact_value(properties, "phone"),
        email=_contact_value(properties, "email"),
        wikipedia=_as_string(properties.get("wikipedia")),
    )


def _city_name(properties: dict[str, Any]) -> str | None:
    """Return a settlement name from a Geoapify feature's properties.

    Geoapify autocomplete carries the settlement name in ``city``; ``name``,
    ``address_line1`` and the first ``formatted`` segment are fallbacks so a
    usable suggestion is never dropped when a field is absent.
    """
    for key in ("city", "name", "address_line1"):
        value = _as_string(properties.get(key))
        if value:
            return value
    formatted = _as_string(properties.get("formatted"))
    if formatted:
        return _as_string(formatted.split(",", 1)[0])
    return None


def _fold(value: str) -> str:
    """Lowercase and strip diacritics so matching is accent-insensitive."""
    decomposed = unicodedata.normalize("NFKD", value)
    without_marks = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    return " ".join(without_marks.split()).lower()


def _matches_city_query(name: str, query: str) -> bool:
    """Return True when a suggested city name plausibly matches the typed query.

    Geoapify Autocomplete is typo/fuzzy tolerant and fills the requested
    ``limit`` with loosely related places (e.g. "war" also yields "Karlovy Vary"
    and "Varanasi"). Keep only suggestions whose normalized name starts with the
    query or contains a word that starts with it, so unrelated results are
    dropped deterministically instead of being shown to the user.
    """
    normalized_query = _fold(query)
    if not normalized_query:
        return True
    normalized_name = _fold(name)
    if normalized_name.startswith(normalized_query):
        return True
    return any(word.startswith(normalized_query) for word in normalized_name.split())


def city_suggestions_from_response(
    data: Any, query: str | None = None
) -> list[CitySuggestion]:
    """Parse a Geoapify Autocomplete response into city suggestions.

    Only the fields the frontend needs are returned; every other provider field
    is discarded. Features without a usable name, coordinates, country or
    country code are skipped, and duplicates are collapsed on a stable key so the
    provider repeating a result never yields duplicate suggestions. When
    ``query`` is provided, fuzzy/irrelevant provider matches that do not match
    the typed text are dropped. An unreadable response yields an empty list.
    """
    features = data.get("features") if isinstance(data, dict) else None
    if not isinstance(features, list):
        return []

    suggestions: list[CitySuggestion] = []
    seen: set[Any] = set()
    for feature in features:
        properties = _feature_properties(feature)
        if properties is None:
            continue

        name = _city_name(properties)
        if not name:
            continue
        if query is not None and not _matches_city_query(name, query):
            continue

        latitude = _bounded_number(properties.get("lat"), -90, 90)
        longitude = _bounded_number(properties.get("lon"), -180, 180)
        if latitude is None or longitude is None:
            continue

        country = _as_string(properties.get("country"))
        country_code = _as_string(properties.get("country_code"))
        if country is None or country_code is None:
            continue

        raw_place_id = _as_string(properties.get("place_id"))
        key: Any = (
            raw_place_id
            if raw_place_id
            else (
                normalize_name(name),
                country_code,
                round(latitude, 6),
                round(longitude, 6),
            )
        )
        if key in seen:
            continue
        seen.add(key)

        suggestions.append(
            CitySuggestion(
                name=name,
                country=country,
                country_code=country_code,
                latitude=latitude,
                longitude=longitude,
            )
        )
    return suggestions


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


def extract_places(messages: list[Any]) -> PlaceExtraction:
    """Extract Geoapify places and report how the place-search attempt went.

    Only content returned by the ``search_places`` tool is read. Names,
    coordinates and categories come straight from the Geoapify properties;
    duplicate places across searches are collapsed on a stable identifier
    (falling back to normalized name plus coordinates); malformed or incomplete
    features are skipped. The returned status lets the caller distinguish "no
    search", "failed search", "no usable results" and "valid results".
    """
    index = _tool_call_index(messages)
    outstanding_calls = {
        call_id for call_id, name in index.items() if name in PLACE_SEARCH_TOOLS
    }

    places: list[Place] = []
    seen: set[Any] = set()
    saw_place_message = False
    received = 0
    parsed_payloads = 0

    for message in messages:
        tool_name = getattr(message, "name", None)
        tool_call_id = getattr(message, "tool_call_id", None)
        if isinstance(tool_call_id, str) and tool_call_id in index:
            tool_name = index[tool_call_id]
        if tool_name not in PLACE_SEARCH_TOOLS:
            continue

        saw_place_message = True
        if isinstance(tool_call_id, str):
            outstanding_calls.discard(tool_call_id)

        if getattr(message, "status", None) == "error":
            continue

        received += 1
        data = tool_message_payload(message)
        features = data.get("features") if isinstance(data, dict) else None
        if not isinstance(features, list):
            continue

        parsed_payloads += 1
        for feature in features:
            place, key = _place_from_feature(feature)
            if place is None or key in seen:
                continue
            seen.add(key)
            places.append(place)

    called = saw_place_message or any(
        name in PLACE_SEARCH_TOOLS for name in index.values()
    )
    if not called:
        status = STATUS_NOT_CALLED
    elif places:
        status = STATUS_VALID
    elif parsed_payloads or received:
        # A payload arrived but was unusable or unreadable: never trust the
        # model's places in this case.
        status = STATUS_INVALID
    else:
        # Place-search calls were made but produced no payload at all.
        status = STATUS_FAILED

    return PlaceExtraction(places=places, status=status)


def places_from_tool_messages(messages: list[Any]) -> list[Place]:
    """Return only the extracted places (see :func:`extract_places`)."""
    return extract_places(messages).places


def merge_places(deterministic: list[Place], llm_places: list[Place]) -> list[Place]:
    """Return authoritative places enriched with matching LLM annotations.

    The deterministic places are authoritative for name, coordinates and
    category; only the free-text ``description`` and ``rating`` are borrowed
    from an LLM place matched by normalized name. LLM places that do not match
    an extracted place are dropped, so the model can never add or relabel a
    place. When no deterministic places exist, the LLM list is returned with its
    coordinates explicitly marked unverified.
    """
    if not deterministic:
        return [
            place.model_copy(update={"coordinates_verified": False})
            for place in llm_places
        ]

    enrichment: dict[str, Place] = {}
    for place in llm_places:
        enrichment.setdefault(normalize_name(place.name), place)

    merged: list[Place] = []
    for place in deterministic:
        extra = enrichment.get(normalize_name(place.name))
        if extra is None:
            merged.append(place)
            continue
        merged.append(
            place.model_copy(
                update={
                    "description": place.description or extra.description,
                    "rating": (
                        place.rating if place.rating is not None else extra.rating
                    ),
                }
            )
        )
    return merged
