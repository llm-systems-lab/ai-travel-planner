"""Travel Discovery MCP server exposing Geoapify place search tools.

The server reuses the existing :class:`GeoapifyClient` and shares a single
client for the whole server lifetime via a lifespan context manager.

Run with stdio transport::

    uv run python -m travel_agent.mcp_servers.travel_discovery.server
"""

import logging
import math
import re
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from travel_agent.integrations.geoapify import (
    AIRPORT_CATEGORY,
    MAX_PLACES_LIMIT,
    MIN_PLACES_LIMIT,
    GeoapifyClient,
    GeoapifyError,
)
from travel_agent.schemas import (
    MAX_LATITUDE,
    MAX_LONGITUDE,
    MIN_LATITUDE,
    MIN_LONGITUDE,
)

logger = logging.getLogger(__name__)

# Places are researched over a wide area around the destination so attractions
# outside the immediate centre are discovered too. Callers may override the
# radius, but the default is deliberately wider than the old 5 km search.
PLACE_SEARCH_RADIUS_METERS = 15_000

# Geoapify's own default page size is 20, which is too small for a multi-day
# trip. A larger default page is requested so the destination research yields
# enough places; callers may lower or raise it (clamped by the client).
DEFAULT_PLACES_LIMIT = 60

# Airports are farther from a city centre than typical places; a wider fixed
# radius is used while still going through the shared ``search_places`` call.
# The radius is not exposed as a tool argument so it cannot be overridden.
AIRPORT_SEARCH_RADIUS_METERS = 100_000

# Google Flights / SerpApi accept a limited number of IATA codes per location;
# cap discovery to the ten best-ranked airports for each requested city.
MAX_AIRPORT_CODES = 10

# Geoapify returns 20 places by default; airports are sparse, so request a
# larger page explicitly so a wide radius is not silently truncated before the
# nearest-first ranking runs. Still a single request per city.
AIRPORT_SEARCH_LIMIT = 50
_EARTH_RADIUS_KM = 6371.0

# A caller-supplied place-search radius is bounded so a runaway value cannot be
# sent to Geoapify; the default is well inside this range.
MIN_PLACE_SEARCH_RADIUS_METERS = 1
MAX_PLACE_SEARCH_RADIUS_METERS = 50_000

_IATA_PATTERN = re.compile(r"^[A-Z]{3}$")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _require_range(name: str, value: Any, low: int | float, high: int | float) -> None:
    """Reject an out-of-range MCP tool argument before any HTTP call."""
    if not _is_number(value) or not (float(low) <= float(value) <= float(high)):
        raise ValueError(f"{name} must be between {low} and {high}")


def _validate_coordinates(latitude: Any, longitude: Any) -> None:
    _require_range("latitude", latitude, MIN_LATITUDE, MAX_LATITUDE)
    _require_range("longitude", longitude, MIN_LONGITUDE, MAX_LONGITUDE)


@asynccontextmanager
async def _lifespan(_server: MCPServer) -> AsyncGenerator[GeoapifyClient]:
    """Provide a single shared ``GeoapifyClient`` for the server's lifetime."""
    async with GeoapifyClient() as client:
        yield client


server = MCPServer("travel-discovery", lifespan=_lifespan)


def _client(ctx: Context[GeoapifyClient]) -> GeoapifyClient:
    return ctx.request_context.lifespan_context


_PLACE_PROPERTY_FIELDS = ("name", "categories", "lat", "lon", "place_id")
_GEOCODE_PROPERTY_FIELDS = ("name", "lat", "lon", "formatted")


def _prune_place_feature(feature: Any) -> dict[str, Any] | None:
    """Keep only the feature fields consumed by ``places.py``."""
    properties = feature.get("properties") if isinstance(feature, dict) else None
    if not isinstance(properties, dict):
        return None
    return {
        "properties": {
            key: properties[key] for key in _PLACE_PROPERTY_FIELDS if key in properties
        }
    }


def _prune_places_response(response: Any) -> Any:
    """Project a Geoapify Places response to the minimal feature set."""
    if not isinstance(response, dict):
        return response
    features = response.get("features")
    if not isinstance(features, list):
        return response
    pruned = [
        item
        for item in (_prune_place_feature(feature) for feature in features)
        if item is not None
    ]
    result: dict[str, Any] = {"features": pruned}
    if "type" in response:
        result["type"] = response["type"]
    return result


def _prune_geocode_response(response: Any) -> Any:
    """Keep only the first feature's name, coordinates and formatted address."""
    if not isinstance(response, dict):
        return response
    features = response.get("features")
    if not isinstance(features, list) or not features:
        return response
    first = features[0]
    properties = first.get("properties") if isinstance(first, dict) else None
    if not isinstance(properties, dict):
        return response
    pruned_properties = {
        key: properties[key] for key in _GEOCODE_PROPERTY_FIELDS if key in properties
    }
    result: dict[str, Any] = {"features": [{"properties": pruned_properties}]}
    if "type" in response:
        result["type"] = response["type"]
    return result


@server.tool()
async def geocode(
    ctx: Context[GeoapifyClient],
    address: str,
) -> dict[str, Any]:
    """Convert an address or place name into coordinates.

    Returns only the matched location's name, coordinates and formatted
    address.
    """
    client = _client(ctx)
    try:
        result = await client.geocode(address)
    except GeoapifyError as exc:
        logger.warning("Geocoding failed for %r: %s", address, exc)
        raise RuntimeError(f"Geocoding failed: {exc}") from exc
    logger.info("Geocoded %r", address)
    return _prune_geocode_response(result)


@server.tool()
async def search_places(
    ctx: Context[GeoapifyClient],
    latitude: float,
    longitude: float,
    categories: str | list[str],
    radius: int = PLACE_SEARCH_RADIUS_METERS,
    limit: int = DEFAULT_PLACES_LIMIT,
) -> dict[str, Any]:
    """Search for places near coordinates by Geoapify category.

    ``categories`` is a single Geoapify category or a list of categories. Only
    categories in the application allowlist are accepted; unsupported categories
    are rejected before any request is made. ``radius`` is in meters and defaults
    to a wide :data:`PLACE_SEARCH_RADIUS_METERS` around the coordinates so
    attractions beyond the immediate centre are found too. ``limit`` is the
    maximum number of results per page; it defaults to a value larger than
    Geoapify's 20 so multi-day trips get enough places. Returns a minimal
    Geoapify Places response (name, categories, coordinates and place id per
    feature).
    """
    _validate_coordinates(latitude, longitude)
    _require_range(
        "radius",
        radius,
        MIN_PLACE_SEARCH_RADIUS_METERS,
        MAX_PLACE_SEARCH_RADIUS_METERS,
    )
    _require_range("limit", limit, MIN_PLACES_LIMIT, MAX_PLACES_LIMIT)
    client = _client(ctx)
    try:
        response = await client.search_places(
            latitude, longitude, categories, radius, limit
        )
    except GeoapifyError as exc:
        raise RuntimeError(f"Place search failed: {exc}") from exc
    return _prune_places_response(response)


def _valid_iata(value: Any) -> str | None:
    """Return an upper-case 3-letter IATA code, or ``None`` when invalid."""
    if not isinstance(value, str):
        return None
    code = value.strip().upper()
    return code if _IATA_PATTERN.fullmatch(code) else None


def _feature_iata(properties: dict[str, Any]) -> str | None:
    """Extract a valid IATA code from a Geoapify feature's properties."""
    for key in ("iata_code", "iata"):
        code = _valid_iata(properties.get(key))
        if code is not None:
            return code
    datasource = properties.get("datasource")
    if isinstance(datasource, dict):
        raw = datasource.get("raw")
        if isinstance(raw, dict):
            for key, value in raw.items():
                if "iata" in str(key).lower():
                    code = _valid_iata(value)
                    if code is not None:
                        return code
    return None


def airport_from_feature(feature: Any) -> dict[str, Any] | None:
    """Map one Geoapify feature into a structured airport, or ``None``."""
    properties = feature.get("properties") if isinstance(feature, dict) else None
    if not isinstance(properties, dict):
        return None

    name = properties.get("name")
    if not isinstance(name, str) or not name.strip():
        return None

    latitude = properties.get("lat")
    longitude = properties.get("lon")
    if isinstance(latitude, bool) or not isinstance(latitude, (int, float)):
        return None
    if isinstance(longitude, bool) or not isinstance(longitude, (int, float)):
        return None

    address = (
        properties.get("address_line2")
        or properties.get("formatted")
        or properties.get("address_line1")
    )
    return {
        "name": name.strip(),
        "iata": _feature_iata(properties),
        "address": address if isinstance(address, str) else None,
        "latitude": float(latitude),
        "longitude": float(longitude),
    }


def airports_from_response(response: Any) -> list[dict[str, Any]]:
    """Map a Geoapify Places response into a list of structured airports."""
    features = response.get("features") if isinstance(response, dict) else None
    airports: list[dict[str, Any]] = []
    if isinstance(features, list):
        for feature in features:
            airport = airport_from_feature(feature)
            if airport is not None:
                airports.append(airport)
    return airports


def valid_iata_codes(airports: list[dict[str, Any]]) -> list[str]:
    """Return the unique, order-preserving valid IATA codes from ``airports``."""
    seen: set[str] = set()
    codes: list[str] = []
    for airport in airports:
        code = _valid_iata(airport.get("iata"))
        if code is not None and code not in seen:
            seen.add(code)
            codes.append(code)
    return codes


def _distance_km(
    latitude: float,
    longitude: float,
    other_latitude: float,
    other_longitude: float,
) -> float:
    """Return the great-circle distance in kilometres between two points."""
    lat1 = math.radians(latitude)
    lat2 = math.radians(other_latitude)
    delta_lat = lat2 - lat1
    delta_lon = math.radians(other_longitude - longitude)
    haversine = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_KM * math.asin(math.sqrt(min(1.0, haversine)))


def _rank_airports(
    airports: list[dict[str, Any]], latitude: float, longitude: float
) -> list[dict[str, Any]]:
    """Order airports by commercial relevance, then distance to the city.

    Geoapify exposes neither airport size nor passenger traffic, so the only
    available relevance signal is a valid IATA code: an airport with a code
    supports scheduled commercial passenger service, while one without a code
    cannot be used for a flight search. Airports with a code are ranked first;
    within each group the nearest airport to the requested coordinates comes
    first. Ties keep the provider's order, which keeps the ranking stable.
    """

    def sort_key(airport: dict[str, Any]) -> tuple[int, float]:
        has_code = _valid_iata(airport.get("iata")) is not None
        distance = _distance_km(
            latitude, longitude, airport["latitude"], airport["longitude"]
        )
        return (0 if has_code else 1, distance)

    return sorted(airports, key=sort_key)


@server.tool()
async def search_airports(
    ctx: Context[GeoapifyClient],
    latitude: float,
    longitude: float,
    city: str | None = None,
) -> dict[str, Any]:
    """Search for international airports near coordinates.

    The search always uses a fixed 100 km (100000 m) radius around the given
    coordinates; the radius is not a tool argument and cannot be changed.
    Discovery requests an explicit Geoapify page of :data:`AIRPORT_SEARCH_LIMIT`
    results so a wider radius is not silently truncated before ranking, then is
    limited to the 10 most relevant airports (those with a valid IATA code
    first, then the nearest to the coordinates) to respect the SerpApi limit on
    IATA codes per location. ``city`` is an optional label used only for
    logging. Returns structured airports (``name``, ``iata``, ``address``,
    ``latitude``, ``longitude``) and the list of valid ``iata_codes``
    discovered, in ranked order, without duplicates.
    """
    _validate_coordinates(latitude, longitude)
    client = _client(ctx)
    label = city or f"({latitude}, {longitude})"
    try:
        response = await client.search_places(
            latitude,
            longitude,
            AIRPORT_CATEGORY,
            AIRPORT_SEARCH_RADIUS_METERS,
            limit=AIRPORT_SEARCH_LIMIT,
        )
    except GeoapifyError as exc:
        logger.warning("Airport search failed for %s: %s", label, exc)
        raise RuntimeError(f"Airport search failed: {exc}") from exc

    airports = airports_from_response(response)
    ranked = _rank_airports(airports, latitude, longitude)[:MAX_AIRPORT_CODES]
    codes = valid_iata_codes(ranked)

    logger.info(
        "Airport discovery for %s: %d airports found; IATA codes: %s",
        label,
        len(airports),
        codes,
    )
    return {"airports": ranked, "iata_codes": codes}


def main() -> None:
    """Run the server using stdio transport."""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
