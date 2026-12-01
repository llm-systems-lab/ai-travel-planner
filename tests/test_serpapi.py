"""Tests for the SerpApi integration."""

from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager

import httpx
import pytest

from travel_agent.config import Settings
from travel_agent.integrations.serpapi import SerpApiClient, SerpApiError

Handler = Callable[[httpx.Request], httpx.Response]


@asynccontextmanager
async def make_client(handler: Handler) -> AsyncGenerator[SerpApiClient]:
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        yield SerpApiClient(api_key="test-key", client=http_client)


@pytest.mark.asyncio
async def test_search_flights_sends_expected_params() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"best_flights": []})

    async with make_client(handler) as client:
        result = await client.search_flights(
            departure_id="CDG",
            arrival_id="AUS",
            outbound_date="2026-01-01",
            return_date="2026-01-08",
            adults=2,
        )

    assert result == {"best_flights": []}
    assert captured["engine"] == "google_flights"
    assert captured["api_key"] == "test-key"
    assert captured["departure_id"] == "CDG"
    assert captured["arrival_id"] == "AUS"
    assert captured["outbound_date"] == "2026-01-01"
    assert captured["return_date"] == "2026-01-08"
    assert captured["type"] == "1"
    assert captured["adults"] == "2"


@pytest.mark.asyncio
async def test_search_flights_omits_return_date_when_not_provided() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={})

    async with make_client(handler) as client:
        await client.search_flights(
            departure_id="CDG",
            arrival_id="AUS",
            outbound_date="2026-01-01",
        )

    assert "return_date" not in captured
    assert captured["type"] == "2"


@pytest.mark.asyncio
async def test_search_flights_forwards_departure_token() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"best_flights": []})

    async with make_client(handler) as client:
        await client.search_flights(
            departure_id="WAW",
            arrival_id="LHR",
            outbound_date="2026-12-15",
            return_date="2026-12-18",
            departure_token="outbound-token-123",
        )

    assert captured["departure_token"] == "outbound-token-123"
    assert captured["type"] == "1"


@pytest.mark.asyncio
async def test_search_flights_logs_sanitized_params_without_api_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"best_flights": []})

    with caplog.at_level("INFO", logger="travel_agent.integrations.serpapi.client"):
        async with make_client(handler) as client:
            await client.search_flights(
                departure_id="WAW",
                arrival_id="LHR",
                outbound_date="2026-12-15",
                return_date="2026-12-18",
            )

    messages = [record.getMessage() for record in caplog.records]
    assert any(
        "departure_id=WAW" in message
        and "arrival_id=LHR" in message
        and "type=1" in message
        for message in messages
    )
    assert not any("test-key" in message for message in messages)


@pytest.mark.asyncio
async def test_search_hotels_sends_expected_params() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"properties": []})

    async with make_client(handler) as client:
        result = await client.search_hotels(
            q="Paris hotels",
            check_in_date="2026-01-01",
            check_out_date="2026-01-05",
            adults=2,
        )

    assert result == {"properties": []}
    assert captured["engine"] == "google_hotels"
    assert captured["api_key"] == "test-key"
    assert captured["q"] == "Paris hotels"
    assert captured["check_in_date"] == "2026-01-01"
    assert captured["check_out_date"] == "2026-01-05"
    assert captured["adults"] == "2"


@pytest.mark.asyncio
async def test_api_level_error_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": "Invalid API key"})

    async with make_client(handler) as client:
        with pytest.raises(SerpApiError, match="Invalid API key"):
            await client.search_flights(
                departure_id="CDG",
                arrival_id="AUS",
                outbound_date="2026-01-01",
            )


@pytest.mark.asyncio
async def test_http_error_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "Unauthorized"})

    async with make_client(handler) as client:
        with pytest.raises(SerpApiError, match="HTTP 401"):
            await client.search_hotels(
                q="Paris hotels",
                check_in_date="2026-01-01",
                check_out_date="2026-01-05",
            )


@pytest.mark.asyncio
async def test_invalid_json_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    async with make_client(handler) as client:
        with pytest.raises(SerpApiError, match="invalid JSON"):
            await client.search_flights(
                departure_id="CDG",
                arrival_id="AUS",
                outbound_date="2026-01-01",
            )


@pytest.mark.asyncio
async def test_timeout_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out")

    async with make_client(handler) as client:
        with pytest.raises(SerpApiError):
            await client.search_flights(
                departure_id="CDG",
                arrival_id="AUS",
                outbound_date="2026-01-01",
            )


def test_missing_api_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)

    with pytest.raises(SerpApiError, match="SERPAPI_API_KEY"):
        SerpApiClient(settings=Settings(_env_file=None))


def test_api_key_argument_overrides_settings() -> None:
    client = SerpApiClient(api_key="explicit-key")

    assert client._api_key == "explicit-key"
