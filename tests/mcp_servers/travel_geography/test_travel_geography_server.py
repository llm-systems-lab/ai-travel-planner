"""Tests for the Travel Geography MCP server."""

from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from mcp.server.mcpserver import Context

from travel_agent.integrations.openrouteservice import OpenRouteServiceError
from travel_agent.mcp_servers.travel_geography.server import (
    get_directions,
    get_distance_matrix,
    server,
)

COORDINATES = [[21.0122, 52.2297], [21.0067, 52.2319]]


class _FakeRequestContext:
    def __init__(self, client: Any) -> None:
        self.lifespan_context = client


class _FakeContext:
    def __init__(self, client: Any) -> None:
        self.request_context = _FakeRequestContext(client)


def _context(client: Any) -> Context[Any]:
    return cast("Context[Any]", _FakeContext(client))


@pytest.mark.asyncio
async def test_tools_are_registered() -> None:
    names = {tool.name for tool in await server.list_tools()}

    assert names == {"get_directions", "get_distance_matrix"}


@pytest.mark.asyncio
async def test_tool_schemas_exclude_context() -> None:
    for tool in await server.list_tools():
        assert "ctx" not in tool.input_schema.get("properties", {})


@pytest.mark.asyncio
async def test_get_directions_calls_client() -> None:
    client = AsyncMock()
    client.get_directions.return_value = {"routes": []}
    ctx = _context(client)

    result = await get_directions(
        ctx=ctx, coordinates=COORDINATES, profile="cycling-regular"
    )

    assert result == {"routes": []}
    client.get_directions.assert_awaited_once_with(COORDINATES, "cycling-regular")


@pytest.mark.asyncio
async def test_get_directions_defaults_profile() -> None:
    client = AsyncMock()
    client.get_directions.return_value = {"routes": []}
    ctx = _context(client)

    await get_directions(ctx=ctx, coordinates=COORDINATES)

    client.get_directions.assert_awaited_once_with(COORDINATES, "driving-car")


@pytest.mark.asyncio
async def test_get_distance_matrix_calls_client() -> None:
    client = AsyncMock()
    client.get_distance_matrix.return_value = {"durations": [], "distances": []}
    ctx = _context(client)

    result = await get_distance_matrix(ctx=ctx, locations=COORDINATES)

    assert result == {"durations": [], "distances": []}
    client.get_distance_matrix.assert_awaited_once_with(
        COORDINATES, "driving-car", metrics=["distance", "duration"]
    )


@pytest.mark.asyncio
async def test_get_distance_matrix_custom_profile() -> None:
    client = AsyncMock()
    client.get_distance_matrix.return_value = {"durations": [], "distances": []}
    ctx = _context(client)

    await get_distance_matrix(ctx=ctx, locations=COORDINATES, profile="foot-walking")

    client.get_distance_matrix.assert_awaited_once_with(
        COORDINATES, "foot-walking", metrics=["distance", "duration"]
    )


@pytest.mark.asyncio
async def test_get_directions_error_is_wrapped() -> None:
    client = AsyncMock()
    client.get_directions.side_effect = OpenRouteServiceError("HTTP 401.")
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Directions request failed"):
        await get_directions(ctx=ctx, coordinates=COORDINATES)


@pytest.mark.asyncio
async def test_get_distance_matrix_error_is_wrapped() -> None:
    client = AsyncMock()
    client.get_distance_matrix.side_effect = OpenRouteServiceError("HTTP 500.")
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Distance matrix request failed"):
        await get_distance_matrix(ctx=ctx, locations=COORDINATES)
