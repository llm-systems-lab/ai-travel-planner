"""Tests for the Travel Conditions MCP server."""

from datetime import date, datetime
from typing import Any, cast
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from mcp.server.mcpserver import Context

from travel_agent.integrations.infoplaza import InfoplazaError
from travel_agent.mcp_servers.travel_conditions import server as conditions
from travel_agent.mcp_servers.travel_conditions.server import (
    MAX_FORECAST_DAYS,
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


def _epoch(day: date, timezone: str) -> int:
    return int(
        datetime(day.year, day.month, day.day, tzinfo=ZoneInfo(timezone)).timestamp()
    )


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
    client.get_forecast.return_value = {"daily": []}
    ctx = _context(client)

    result = await get_weather_forecast(ctx=ctx, latitude=52.52, longitude=13.41)

    assert result == {"daily": []}
    client.get_forecast.assert_awaited_once_with(52.52, 13.41, max_daily=7)


@pytest.mark.asyncio
async def test_get_weather_forecast_custom_days() -> None:
    client = AsyncMock()
    client.get_forecast.return_value = {"daily": []}
    ctx = _context(client)

    await get_weather_forecast(
        ctx=ctx, latitude=52.52, longitude=13.41, forecast_days=3
    )

    client.get_forecast.assert_awaited_once_with(52.52, 13.41, max_daily=3)


@pytest.mark.asyncio
async def test_get_weather_forecast_error_is_wrapped() -> None:
    client = AsyncMock()
    client.get_forecast.side_effect = InfoplazaError("Infoplaza returned HTTP 400.")
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Weather forecast request failed"):
        await get_weather_forecast(ctx=ctx, latitude=52.52, longitude=13.41)


@pytest.mark.asyncio
async def test_get_weather_forecast_prunes_metadata() -> None:
    client = AsyncMock()
    client.get_forecast.return_value = {
        "latitude": 52.52,
        "longitude": 13.41,
        "location": "Berlin",
        "country": "DE",
        "timezone": "Europe/Berlin",
        "currently": {"temperature": 5},
        "daily": [
            {
                "time": 1788300000,
                "icon": "A",
                "iconExtended": "A004D",
                "temperatureHigh": 9.0,
                "temperatureLow": 3.0,
                "precipProbability": 0.2,
                "precipIntensity": 0.0,
                "windSpeed": 4.2,
                "humidity": 0.7,
                "uvIndex": 1,
            }
        ],
        "hourly": [{"time": 1788300000}],
    }
    ctx = _context(client)

    result = await get_weather_forecast(ctx=ctx, latitude=52.52, longitude=13.41)

    assert set(result) == {"latitude", "longitude", "timezone", "daily"}
    assert set(result["daily"][0]) == {
        "time",
        "icon",
        "iconExtended",
        "temperatureHigh",
        "temperatureLow",
        "precipProbability",
        "precipIntensity",
        "windSpeed",
    }


@pytest.mark.asyncio
async def test_get_weather_forecast_sizes_horizon_for_trip_dates() -> None:
    client = AsyncMock()
    client.get_forecast.return_value = {"daily": []}
    ctx = _context(client)

    await get_weather_forecast(
        ctx=ctx,
        latitude=52.52,
        longitude=13.41,
        start_date="2026-12-08",
        end_date="2026-12-16",
    )

    client.get_forecast.assert_awaited_once_with(
        52.52, 13.41, max_daily=conditions._days_until(date(2026, 12, 16))
    )


@pytest.mark.asyncio
async def test_get_weather_forecast_filters_to_trip_window() -> None:
    timezone = "Europe/London"
    dates = [
        date(2026, 12, 7),
        date(2026, 12, 8),
        date(2026, 12, 16),
        date(2026, 12, 17),
    ]
    client = AsyncMock()
    client.get_forecast.return_value = {
        "latitude": 51.5,
        "longitude": -0.13,
        "timezone": timezone,
        "daily": [
            {
                "time": _epoch(day, timezone),
                "iconExtended": f"CODE{index}",
                "temperatureHigh": 9.0 + index,
            }
            for index, day in enumerate(dates)
        ],
    }
    ctx = _context(client)

    result = await get_weather_forecast(
        ctx=ctx,
        latitude=51.5,
        longitude=-0.13,
        start_date="2026-12-08",
        end_date="2026-12-16",
    )

    assert result["daily"] == [
        {
            "time": _epoch(date(2026, 12, 8), timezone),
            "iconExtended": "CODE1",
            "temperatureHigh": 10.0,
        },
        {
            "time": _epoch(date(2026, 12, 16), timezone),
            "iconExtended": "CODE2",
            "temperatureHigh": 11.0,
        },
    ]


@pytest.mark.asyncio
async def test_get_weather_forecast_no_days_returns_no_days() -> None:
    client = AsyncMock()
    client.get_forecast.return_value = {
        "latitude": 52.52,
        "longitude": 13.41,
        "timezone": "Europe/Berlin",
        "daily": [],
    }
    ctx = _context(client)

    result = await get_weather_forecast(
        ctx=ctx,
        latitude=52.52,
        longitude=13.41,
        start_date="2026-12-08",
        end_date="2026-12-16",
    )

    assert result["daily"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("latitude", [90.1, -90.5, 100.0])
async def test_get_weather_forecast_rejects_out_of_range_latitude(
    latitude: float,
) -> None:
    client = AsyncMock()
    ctx = _context(client)

    with pytest.raises(ValueError, match="latitude"):
        await get_weather_forecast(ctx=ctx, latitude=latitude, longitude=13.41)

    client.get_forecast.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_weather_forecast_rejects_out_of_range_longitude() -> None:
    client = AsyncMock()
    ctx = _context(client)

    with pytest.raises(ValueError, match="longitude"):
        await get_weather_forecast(ctx=ctx, latitude=52.52, longitude=200.0)

    client.get_forecast.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("days", [0, -1, MAX_FORECAST_DAYS + 1])
async def test_get_weather_forecast_rejects_out_of_range_forecast_days(
    days: int,
) -> None:
    client = AsyncMock()
    ctx = _context(client)

    with pytest.raises(ValueError, match="forecast_days"):
        await get_weather_forecast(
            ctx=ctx, latitude=52.52, longitude=13.41, forecast_days=days
        )

    client.get_forecast.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_weather_forecast_accepts_boundary_forecast_days() -> None:
    client = AsyncMock()
    client.get_forecast.return_value = {"daily": []}
    ctx = _context(client)

    await get_weather_forecast(
        ctx=ctx, latitude=52.52, longitude=13.41, forecast_days=MAX_FORECAST_DAYS
    )

    client.get_forecast.assert_awaited_once_with(
        52.52, 13.41, max_daily=MAX_FORECAST_DAYS
    )
