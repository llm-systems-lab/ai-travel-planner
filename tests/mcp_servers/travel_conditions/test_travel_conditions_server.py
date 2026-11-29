"""Tests for the Travel Conditions MCP server."""

from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from mcp.server.mcpserver import Context

from travel_agent.integrations.open_meteo import OpenMeteoError
from travel_agent.mcp_servers.travel_conditions.server import (
    get_weather_forecast,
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
async def test_tool_is_registered() -> None:
    names = {tool.name for tool in await server.list_tools()}

    assert names == {"get_weather_forecast"}


@pytest.mark.asyncio
async def test_tool_schema_excludes_context() -> None:
    for tool in await server.list_tools():
        assert "ctx" not in tool.input_schema.get("properties", {})


@pytest.mark.asyncio
async def test_get_weather_forecast_calls_client() -> None:
    client = AsyncMock()
    client.get_forecast.return_value = {"daily": {"time": []}}
    ctx = _context(client)

    result = await get_weather_forecast(ctx=ctx, latitude=52.52, longitude=13.41)

    assert result == {"daily": {"time": []}}
    client.get_forecast.assert_awaited_once_with(52.52, 13.41, 7)


@pytest.mark.asyncio
async def test_get_weather_forecast_custom_days() -> None:
    client = AsyncMock()
    client.get_forecast.return_value = {"daily": {"time": []}}
    ctx = _context(client)

    await get_weather_forecast(
        ctx=ctx, latitude=52.52, longitude=13.41, forecast_days=3
    )

    client.get_forecast.assert_awaited_once_with(52.52, 13.41, 3)


@pytest.mark.asyncio
async def test_get_weather_forecast_error_is_wrapped() -> None:
    client = AsyncMock()
    client.get_forecast.side_effect = OpenMeteoError("Open-Meteo returned HTTP 400.")
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Weather forecast request failed"):
        await get_weather_forecast(ctx=ctx, latitude=52.52, longitude=13.41)
