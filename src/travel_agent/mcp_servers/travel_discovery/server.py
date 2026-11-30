"""Travel Discovery MCP server exposing Geoapify place search tools.

The server reuses the existing :class:`GeoapifyClient` and shares a single
client for the whole server lifetime via a lifespan context manager.

Run with stdio transport::

    uv run python -m travel_agent.mcp_servers.travel_discovery.server
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from travel_agent.integrations.geoapify import (
    ATTRACTION_CATEGORIES,
    RESTAURANT_CATEGORIES,
    GeoapifyClient,
    GeoapifyError,
)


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
        return await client.geocode(address)
    except GeoapifyError as exc:
        raise RuntimeError(f"Geocoding failed: {exc}") from exc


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


def main() -> None:
    """Run the server using stdio transport."""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
