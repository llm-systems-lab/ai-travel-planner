"""Travel Geography MCP server exposing OpenRouteService routing tools.

The server reuses the existing :class:`OpenRouteServiceClient` and shares a
single client for the whole server lifetime via a lifespan context manager.

Run with stdio transport::

    uv run python -m travel_agent.mcp_servers.travel_geography.server
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from travel_agent.integrations.openrouteservice import (
    OpenRouteServiceClient,
    OpenRouteServiceError,
)

DEFAULT_PROFILE = "driving-car"
MATRIX_METRICS = ["distance", "duration"]


@asynccontextmanager
async def _lifespan(_server: MCPServer) -> AsyncGenerator[OpenRouteServiceClient]:
    """Provide a single shared ``OpenRouteServiceClient`` for the lifetime."""
    async with OpenRouteServiceClient() as client:
        yield client


server = MCPServer("travel-geography", lifespan=_lifespan)


def _client(ctx: Context[OpenRouteServiceClient]) -> OpenRouteServiceClient:
    return ctx.request_context.lifespan_context


@server.tool()
async def get_directions(
    ctx: Context[OpenRouteServiceClient],
    coordinates: list[list[float]],
    profile: str = DEFAULT_PROFILE,
) -> dict[str, Any]:
    """Retrieve a route between multiple waypoints.

    ``coordinates`` is a list of ``[longitude, latitude]`` pairs (at least two)
    and ``profile`` is an OpenRouteService routing profile such as
    ``driving-car``, ``cycling-regular`` or ``foot-walking``. Returns the raw
    OpenRouteService response, including distance, duration and route geometry.
    """
    client = _client(ctx)
    try:
        return await client.get_directions(coordinates, profile)
    except OpenRouteServiceError as exc:
        raise RuntimeError(f"Directions request failed: {exc}") from exc


@server.tool()
async def get_distance_matrix(
    ctx: Context[OpenRouteServiceClient],
    locations: list[list[float]],
    profile: str = DEFAULT_PROFILE,
) -> dict[str, Any]:
    """Calculate travel distances and durations between locations.

    ``locations`` is a list of ``[longitude, latitude]`` pairs and ``profile``
    is an OpenRouteService routing profile. Both ``distance`` and ``duration``
    metrics are requested. Returns the raw OpenRouteService response.
    """
    client = _client(ctx)
    try:
        return await client.get_distance_matrix(
            locations, profile, metrics=MATRIX_METRICS
        )
    except OpenRouteServiceError as exc:
        raise RuntimeError(f"Distance matrix request failed: {exc}") from exc


def main() -> None:
    """Run the server using stdio transport."""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
