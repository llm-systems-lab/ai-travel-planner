"""Tests for the Travel Search MCP server."""

from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from mcp.server.mcpserver import Context

from travel_agent.integrations.serpapi import SerpApiError
from travel_agent.mcp_servers.travel_search.server import (
    search_flights,
    search_hotels,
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
    tools = await server.list_tools()
    names = {tool.name for tool in tools}

    assert names == {"search_flights", "search_hotels"}


@pytest.mark.asyncio
async def test_tool_schemas_exclude_context() -> None:
    tools = {tool.name: tool for tool in await server.list_tools()}

    for tool in tools.values():
        assert "ctx" not in tool.input_schema.get("properties", {})


@pytest.mark.asyncio
async def test_search_flights_calls_client() -> None:
    client = AsyncMock()
    client.search_flights.return_value = {"best_flights": []}
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-20",
        ctx=ctx,
    )

    assert result == {"best_flights": []}
    client.search_flights.assert_awaited_once_with(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-20",
        type=2,
    )


@pytest.mark.asyncio
async def test_search_flights_omits_return_date() -> None:
    client = AsyncMock()
    client.search_flights.return_value = {"best_flights": []}
    ctx = _context(client)

    await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        ctx=ctx,
    )

    client.search_flights.assert_awaited_once_with(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date=None,
        type=2,
    )


@pytest.mark.asyncio
async def test_search_flights_forwards_comma_separated_airport_codes() -> None:
    client = AsyncMock()
    client.search_flights.return_value = {"best_flights": []}
    ctx = _context(client)

    await search_flights(
        departure_id="LHR,LGW,STN",
        arrival_id="CDG,ORY",
        outbound_date="2026-12-15",
        ctx=ctx,
    )

    # Multiple discovered airports are forwarded in a single search, unchanged.
    client.search_flights.assert_awaited_once_with(
        departure_id="LHR,LGW,STN",
        arrival_id="CDG,ORY",
        outbound_date="2026-12-15",
        return_date=None,
        type=2,
    )


@pytest.mark.asyncio
async def test_search_hotels_calls_client() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {"properties": []}
    ctx = _context(client)

    result = await search_hotels(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        ctx=ctx,
    )

    assert result == {"properties": [], "hotels": []}
    client.search_hotels.assert_awaited_once_with(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
    )


@pytest.mark.asyncio
async def test_search_flights_error_is_wrapped() -> None:
    client = AsyncMock()
    client.search_flights.side_effect = SerpApiError("SerpApi returned HTTP 401.")
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Flight search failed"):
        await search_flights(
            departure_id="WAW",
            arrival_id="LHR",
            outbound_date="2026-12-15",
            ctx=ctx,
        )


@pytest.mark.asyncio
async def test_search_flights_no_results_returns_structured_response() -> None:
    client = AsyncMock()
    client.search_flights.side_effect = SerpApiError(
        "SerpApi error: Google Flights hasn't returned any results for this query."
    )
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        ctx=ctx,
    )

    assert result == {
        "status": "no_results",
        "flights": [],
        "message": (
            "No flights were found for this search. "
            "Do not repeat the same flight search. "
            "Continue with hotel search."
        ),
    }


@pytest.mark.asyncio
async def test_search_hotels_error_is_wrapped() -> None:
    client = AsyncMock()
    client.search_hotels.side_effect = SerpApiError("SerpApi error: Invalid API key")
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Hotel search failed"):
        await search_hotels(
            q="hotels in Paris",
            check_in_date="2026-12-15",
            check_out_date="2026-12-20",
            ctx=ctx,
        )
