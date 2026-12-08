"""Tests for the Travel Conditions MCP server."""

from datetime import date
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from mcp.server.mcpserver import Context

from travel_agent.integrations.open_meteo import OpenMeteoError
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


@pytest.mark.asyncio
async def test_get_weather_forecast_prunes_metadata() -> None:
    client = AsyncMock()
    client.get_forecast.return_value = {
        "latitude": 52.52,
        "longitude": 13.41,
        "generationtime_ms": 0.5,
        "utc_offset_seconds": 3600,
        "timezone": "Europe/Berlin",
        "timezone_abbreviation": "CET",
        "elevation": 34.0,
        "daily_units": {"time": "iso8601", "temperature_2m_max": "°C"},
        "daily": {
            "time": ["2026-12-15"],
            "weather_code": [1],
            "temperature_2m_max": [9.0],
            "temperature_2m_min": [3.0],
            "precipitation_probability_max": [20],
            "precipitation_sum": [0.0],
            "wind_speed_10m_max": [15.0],
            "sunrise": ["2026-12-15T08:00"],
        },
    }
    ctx = _context(client)

    result = await get_weather_forecast(ctx=ctx, latitude=52.52, longitude=13.41)

    assert set(result) == {"latitude", "longitude", "timezone", "daily"}
    assert set(result["daily"]) == {
        "time",
        "weather_code",
        "temperature_2m_max",
        "temperature_2m_min",
        "precipitation_probability_max",
        "precipitation_sum",
        "wind_speed_10m_max",
    }


@pytest.mark.asyncio
async def test_get_weather_forecast_passes_explicit_trip_dates() -> None:
    client = AsyncMock()
    client.get_forecast.return_value = {"daily": {"time": []}}
    ctx = _context(client)

    await get_weather_forecast(
        ctx=ctx,
        latitude=52.52,
        longitude=13.41,
        start_date="2026-12-08",
        end_date="2026-12-16",
    )

    client.get_forecast.assert_awaited_once_with(
        52.52, 13.41, start_date=date(2026, 12, 8), end_date=date(2026, 12, 16)
    )


@pytest.mark.asyncio
async def test_get_weather_forecast_filters_to_trip_window() -> None:
    client = AsyncMock()
    client.get_forecast.return_value = {
        "latitude": 52.52,
        "longitude": 13.41,
        "timezone": "Europe/London",
        "daily": {
            "time": [
                "2026-12-07",
                "2026-12-08",
                "2026-12-09",
                "2026-12-16",
                "2026-12-17",
            ],
            "weather_code": [1, 2, 3, 4, 5],
            "temperature_2m_max": [1.0, 2.0, 3.0, 4.0, 5.0],
            "sunrise": ["a", "b", "c", "d", "e"],
        },
    }
    ctx = _context(client)

    result = await get_weather_forecast(
        ctx=ctx,
        latitude=52.52,
        longitude=13.41,
        start_date="2026-12-08",
        end_date="2026-12-16",
    )

    assert result["daily"]["time"] == ["2026-12-08", "2026-12-09", "2026-12-16"]
    assert result["daily"]["weather_code"] == [2, 3, 4]
    assert result["daily"]["temperature_2m_max"] == [2.0, 3.0, 4.0]


@pytest.mark.asyncio
async def test_get_weather_forecast_out_of_horizon_returns_no_days() -> None:
    client = AsyncMock()
    client.get_forecast.side_effect = OpenMeteoError(
        "Open-Meteo error: Parameter 'start_date' is out of allowed range "
        "from 1940-01-01 to 2026-12-10"
    )
    ctx = _context(client)

    result = await get_weather_forecast(
        ctx=ctx,
        latitude=52.52,
        longitude=13.41,
        start_date="2026-12-08",
        end_date="2026-12-16",
    )

    assert result == {"daily": {"time": []}}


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
    client.get_forecast.return_value = {"daily": {"time": []}}
    ctx = _context(client)

    await get_weather_forecast(
        ctx=ctx, latitude=52.52, longitude=13.41, forecast_days=MAX_FORECAST_DAYS
    )

    client.get_forecast.assert_awaited_once_with(52.52, 13.41, MAX_FORECAST_DAYS)
