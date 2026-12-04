"""Tests for the Open-Meteo integration."""

from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from datetime import date

import httpx
import pytest

from travel_agent.integrations.open_meteo import OpenMeteoClient, OpenMeteoError

Handler = Callable[[httpx.Request], httpx.Response]

EXPECTED_DAILY = (
    "weather_code,temperature_2m_max,temperature_2m_min,"
    "precipitation_probability_max,precipitation_sum,wind_speed_10m_max"
)


@asynccontextmanager
async def make_client(handler: Handler) -> AsyncGenerator[OpenMeteoClient]:
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        yield OpenMeteoClient(client=http_client)


@pytest.mark.asyncio
async def test_get_forecast_sends_expected_params() -> None:
    captured: dict[str, str] = {}
    captured_path = ""

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_path
        captured_path = request.url.path
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"daily": {"time": []}})

    async with make_client(handler) as client:
        result = await client.get_forecast(latitude=52.52, longitude=13.41)

    assert result == {"daily": {"time": []}}
    assert captured_path == "/v1/forecast"
    assert captured["latitude"] == "52.52"
    assert captured["longitude"] == "13.41"
    assert captured["daily"] == EXPECTED_DAILY
    assert captured["forecast_days"] == "7"
    assert captured["timezone"] == "auto"


@pytest.mark.asyncio
async def test_get_forecast_forwards_extra_params() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"daily": {"time": []}})

    async with make_client(handler) as client:
        await client.get_forecast(
            latitude=52.52,
            longitude=13.41,
            forecast_days=3,
            temperature_unit="fahrenheit",
        )

    assert captured["forecast_days"] == "3"
    assert captured["temperature_unit"] == "fahrenheit"


@pytest.mark.asyncio
async def test_get_forecast_uses_explicit_trip_dates() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"daily": {"time": []}})

    async with make_client(handler) as client:
        await client.get_forecast(
            latitude=52.52,
            longitude=13.41,
            start_date="2026-12-08",
            end_date="2026-12-16",
        )

    assert captured["start_date"] == "2026-12-08"
    assert captured["end_date"] == "2026-12-16"
    # The date window replaces forecast_days so the forecast never starts today.
    assert "forecast_days" not in captured


@pytest.mark.asyncio
async def test_get_forecast_accepts_date_objects() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"daily": {"time": []}})

    async with make_client(handler) as client:
        await client.get_forecast(
            latitude=1.0,
            longitude=2.0,
            start_date=date(2026, 12, 8),
            end_date=date(2026, 12, 16),
        )

    assert captured["start_date"] == "2026-12-08"
    assert captured["end_date"] == "2026-12-16"
    assert "forecast_days" not in captured


@pytest.mark.asyncio
async def test_http_error_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": True, "reason": "Bad request"})

    async with make_client(handler) as client:
        with pytest.raises(OpenMeteoError, match="HTTP 400"):
            await client.get_forecast(latitude=52.52, longitude=13.41)


@pytest.mark.asyncio
async def test_api_level_error_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"error": True, "reason": "Latitude must be in range"},
        )

    async with make_client(handler) as client:
        with pytest.raises(OpenMeteoError, match="Latitude must be in range"):
            await client.get_forecast(latitude=999.0, longitude=13.41)


@pytest.mark.asyncio
async def test_invalid_json_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    async with make_client(handler) as client:
        with pytest.raises(OpenMeteoError, match="invalid JSON"):
            await client.get_forecast(latitude=52.52, longitude=13.41)


@pytest.mark.asyncio
async def test_timeout_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out")

    async with make_client(handler) as client:
        with pytest.raises(OpenMeteoError):
            await client.get_forecast(latitude=52.52, longitude=13.41)
