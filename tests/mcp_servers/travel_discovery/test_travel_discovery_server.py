"""Tests for the Travel Discovery MCP server."""

from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from mcp.server.mcpserver import Context

from travel_agent.integrations.geoapify import GeoapifyError
from travel_agent.mcp_servers.travel_discovery.server import (
    geocode,
    search_attractions,
    search_places,
    search_restaurants,
    server,
)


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

    assert names == {
        "geocode",
        "search_attractions",
        "search_restaurants",
        "search_places",
    }


@pytest.mark.asyncio
async def test_tool_schemas_exclude_context() -> None:
    for tool in await server.list_tools():
        assert "ctx" not in tool.input_schema.get("properties", {})


@pytest.mark.asyncio
async def test_geocode_calls_client() -> None:
    client = AsyncMock()
    client.geocode.return_value = {"features": []}
    ctx = _context(client)

    result = await geocode(ctx=ctx, address="Eiffel Tower, Paris")

    assert result == {"features": []}
    client.geocode.assert_awaited_once_with("Eiffel Tower, Paris")


@pytest.mark.asyncio
async def test_search_attractions_calls_client() -> None:
    client = AsyncMock()
    client.search_places.return_value = {"features": []}
    ctx = _context(client)

    result = await search_attractions(
        ctx=ctx, latitude=48.8584, longitude=2.2945, radius=1000
    )

    assert result == {"features": []}
    client.search_places.assert_awaited_once_with(
        48.8584, 2.2945, ("tourism.attraction",), 1000
    )


@pytest.mark.asyncio
async def test_search_restaurants_calls_client() -> None:
    client = AsyncMock()
    client.search_places.return_value = {"features": []}
    ctx = _context(client)

    result = await search_restaurants(
        ctx=ctx, latitude=48.8584, longitude=2.2945, radius=500
    )

    assert result == {"features": []}
    client.search_places.assert_awaited_once_with(
        48.8584, 2.2945, ("catering.restaurant",), 500
    )


@pytest.mark.asyncio
async def test_search_places_forwards_categories() -> None:
    client = AsyncMock()
    client.search_places.return_value = {"features": []}
    ctx = _context(client)

    result = await search_places(
        ctx=ctx,
        latitude=48.8584,
        longitude=2.2945,
        categories=["catering.cafe", "catering.bar"],
        radius=750,
    )

    assert result == {"features": []}
    client.search_places.assert_awaited_once_with(
        48.8584, 2.2945, ["catering.cafe", "catering.bar"], 750
    )


@pytest.mark.asyncio
async def test_geocode_error_is_wrapped() -> None:
    client = AsyncMock()
    client.geocode.side_effect = GeoapifyError("Geoapify returned HTTP 401.")
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Geocoding failed"):
        await geocode(ctx=ctx, address="Eiffel Tower, Paris")


@pytest.mark.asyncio
async def test_search_places_error_is_wrapped() -> None:
    client = AsyncMock()
    client.search_places.side_effect = GeoapifyError("Geoapify error: bad category")
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Place search failed"):
        await search_places(
            ctx=ctx,
            latitude=1.0,
            longitude=2.0,
            categories="tourism.attraction",
            radius=100,
        )
