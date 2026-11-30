"""Travel Discovery MCP server exposing Geoapify place search tools.

The server reuses the existing :class:`GeoapifyClient` and shares a single
client for the whole server lifetime via a lifespan context manager.

Run with stdio transport::

    uv run python -m travel_agent.mcp_servers.travel_discovery.server
"""

import logging
import re
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from travel_agent.integrations.geoapify import (
    AIRPORT_CATEGORY,
    ATTRACTION_CATEGORIES,
    RESTAURANT_CATEGORIES,
    GeoapifyClient,
    GeoapifyError,
)

logger = logging.getLogger(__name__)

# Airports are farther from a city centre than typical places; a wider default
# radius is used while still going through the shared ``search_places`` call.
AIRPORT_SEARCH_RADIUS_METERS = 50_000

_IATA_PATTERN = re.compile(r"^[A-Z]{3}$")


@asynccontextmanager
async def _lifespan(_server: MCPServer) -> AsyncGenerator[GeoapifyClient]:
    """Provide a single shared ``GeoapifyClient`` for the server's lifetime."""
    async with GeoapifyClient() as client:
        yield client


server = MCPServer("travel-discovery", lifespan=_lifespan)


def _client(ctx: Context[GeoapifyClient]) -> GeoapifyClient:
    return ctx.request_context.lifespan_context


@server.tool()
async def geocode(
    ctx: Context[GeoapifyClient],
    address: str,
) -> dict[str, Any]:
    """Convert an address or place name into coordinates.

    Returns the raw Geoapify geocoding response, including the matched
    location's coordinates and details.
    """
    client = _client(ctx)
    try:
        result = await client.geocode(address)
    except GeoapifyError as exc:
        logger.warning("Geocoding failed for %r: %s", address, exc)
        raise RuntimeError(f"Geocoding failed: {exc}") from exc
    logger.info("Geocoded %r", address)
    return result


@server.tool()
async def search_attractions(
    ctx: Context[GeoapifyClient],
    latitude: float,
    longitude: float,
    radius: int,
) -> dict[str, Any]:
    """Search for tourist attractions near coordinates.

    ``radius`` is in meters. Returns the raw Geoapify Places response.
    """
    client = _client(ctx)
    try:
        return await client.search_places(
            latitude, longitude, ATTRACTION_CATEGORIES, radius
        )
    except GeoapifyError as exc:
        raise RuntimeError(f"Attraction search failed: {exc}") from exc


@server.tool()
async def search_restaurants(
    ctx: Context[GeoapifyClient],
    latitude: float,
    longitude: float,
    radius: int,
) -> dict[str, Any]:
    """Search for restaurants near coordinates.

    ``radius`` is in meters. Returns the raw Geoapify Places response.
    """
    client = _client(ctx)
    try:
        return await client.search_places(
            latitude, longitude, RESTAURANT_CATEGORIES, radius
        )
    except GeoapifyError as exc:
        raise RuntimeError(f"Restaurant search failed: {exc}") from exc


@server.tool()
async def search_places(
    ctx: Context[GeoapifyClient],
    latitude: float,
    longitude: float,
    categories: str | list[str],
    radius: int,
) -> dict[str, Any]:
    """Search for places near coordinates by Geoapify category.

    ``categories`` is a single Geoapify category or a list of categories and
    ``radius`` is in meters. Only categories in the application allowlist are
    accepted; unsupported categories are rejected before any request is made.
    Returns the raw Geoapify Places response.
    """
    client = _client(ctx)
    try:
        return await client.search_places(latitude, longitude, categories, radius)
    except GeoapifyError as exc:
        raise RuntimeError(f"Place search failed: {exc}") from exc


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


@server.tool()
async def search_airports(
    ctx: Context[GeoapifyClient],
    latitude: float,
    longitude: float,
    radius: int = AIRPORT_SEARCH_RADIUS_METERS,
    city: str | None = None,
) -> dict[str, Any]:
    """Search for international airports near coordinates.

    ``radius`` is in meters; ``city`` is an optional label used only for logging.
    Returns structured airports (``name``, ``iata``, ``address``, ``latitude``,
    ``longitude``) and the list of valid ``iata_codes`` discovered, in order,
    without duplicates.
    """
    client = _client(ctx)
    label = city or f"({latitude}, {longitude})"
    try:
        response = await client.search_places(
            latitude, longitude, AIRPORT_CATEGORY, radius
        )
    except GeoapifyError as exc:
        logger.warning("Airport search failed for %s: %s", label, exc)
        raise RuntimeError(f"Airport search failed: {exc}") from exc

    airports = airports_from_response(response)
    codes = valid_iata_codes(airports)

    logger.info(
        "Airport discovery for %s: %d airports found; IATA codes: %s",
        label,
        len(airports),
        codes,
    )
    return {"airports": airports, "iata_codes": codes}


def main() -> None:
    """Run the server using stdio transport."""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
