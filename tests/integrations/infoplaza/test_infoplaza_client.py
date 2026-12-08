"""Tests for the Infoplaza integration client."""

from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager

import httpx
import pytest

from travel_agent.integrations.infoplaza import InfoplazaClient, InfoplazaError

Handler = Callable[[httpx.Request], httpx.Response]
API_KEY = "test-infoplaza-key"


@asynccontextmanager
async def make_client(
    handler: Handler, *, api_key: str | None = API_KEY
) -> AsyncGenerator[InfoplazaClient]:
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        yield InfoplazaClient(api_key=api_key, client=http_client)


@pytest.mark.asyncio
async def test_get_forecast_sends_expected_params() -> None:
    captured: dict[str, str] = {}
    captured_headers: dict[str, str] = {}
    captured_path = ""

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_path
        captured_path = request.url.path
        captured.update(dict(request.url.params))
        captured_headers.update(request.headers)
        return httpx.Response(
            200, json={"success": True, "data": {"daily": []}, "meta": {}}
        )

    async with make_client(handler) as client:
        result = await client.get_forecast(latitude=52.52, longitude=13.41)

    assert result == {"daily": []}
    assert captured_path == "/v1/weather/forecast"
    assert captured["lat"] == "52.52"
    assert captured["lon"] == "13.41"
    assert captured["max_daily"] == "5"
    assert "max_hourly" not in captured
    assert captured_headers["x-api-key"] == API_KEY


@pytest.mark.asyncio
async def test_get_forecast_returns_unwrapped_payload_unchanged() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"daily": []})

    async with make_client(handler) as client:
        result = await client.get_forecast(latitude=52.52, longitude=13.41)

    assert result == {"daily": []}


@pytest.mark.asyncio
async def test_unsuccessful_envelope_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"success": False, "error": {"message": "Quota exceeded"}},
        )

    async with make_client(handler) as client:
        with pytest.raises(InfoplazaError, match="Quota exceeded"):
            await client.get_forecast(latitude=52.52, longitude=13.41)


@pytest.mark.asyncio
async def test_get_forecast_forwards_optional_horizons() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"daily": []})

    async with make_client(handler) as client:
        await client.get_forecast(
            52.52,
            13.41,
            max_daily=10,
            max_hourly=48,
            max_minutely=0,
            max_daypartly=8,
        )

    assert captured["max_daily"] == "10"
    assert captured["max_hourly"] == "48"
    assert captured["max_minutely"] == "0"
    assert captured["max_daypartly"] == "8"


@pytest.mark.asyncio
async def test_missing_api_key_raises_without_request() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={})

    async with make_client(handler, api_key=None) as client:
        with pytest.raises(InfoplazaError, match="INFOPLAZA_API_KEY"):
            await client.get_forecast(latitude=52.52, longitude=13.41)

    assert requests == []


@pytest.mark.asyncio
async def test_http_error_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    async with make_client(handler) as client:
        with pytest.raises(InfoplazaError, match="HTTP 500"):
            await client.get_forecast(latitude=52.52, longitude=13.41)


@pytest.mark.asyncio
async def test_rate_limit_429_is_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429)

    async with make_client(handler) as client:
        with pytest.raises(InfoplazaError, match="429"):
            await client.get_forecast(latitude=52.52, longitude=13.41)


@pytest.mark.asyncio
async def test_invalid_json_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    async with make_client(handler) as client:
        with pytest.raises(InfoplazaError, match="invalid JSON"):
            await client.get_forecast(latitude=52.52, longitude=13.41)


@pytest.mark.asyncio
async def test_unexpected_response_type_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[1, 2, 3])

    async with make_client(handler) as client:
        with pytest.raises(InfoplazaError, match="unexpected response type"):
            await client.get_forecast(latitude=52.52, longitude=13.41)


@pytest.mark.asyncio
async def test_timeout_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out")

    async with make_client(handler) as client:
        with pytest.raises(InfoplazaError, match="timed out"):
            await client.get_forecast(latitude=52.52, longitude=13.41)
