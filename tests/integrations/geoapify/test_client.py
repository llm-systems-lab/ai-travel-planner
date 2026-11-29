"""Tests for the Geoapify integration."""

from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager

import httpx
import pytest

from travel_agent.config import Settings
from travel_agent.integrations.geoapify import GeoapifyClient, GeoapifyError

Handler = Callable[[httpx.Request], httpx.Response]


@asynccontextmanager
async def make_client(handler: Handler) -> AsyncGenerator[GeoapifyClient]:
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        yield GeoapifyClient(api_key="test-key", client=http_client)


@pytest.mark.asyncio
async def test_geocode_sends_expected_params() -> None:
    captured: dict[str, str] = {}
    captured_path = ""

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_path
        captured_path = request.url.path
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"type": "FeatureCollection", "features": []})

    async with make_client(handler) as client:
        result = await client.geocode("Eiffel Tower, Paris")

    assert result == {"type": "FeatureCollection", "features": []}
    assert captured_path == "/v1/geocode/search"
    assert captured["apiKey"] == "test-key"
    assert captured["text"] == "Eiffel Tower, Paris"


@pytest.mark.asyncio
async def test_search_places_sends_expected_params() -> None:
    captured: dict[str, str] = {}
    captured_path = ""

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_path
        captured_path = request.url.path
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"type": "FeatureCollection", "features": []})

    async with make_client(handler) as client:
        result = await client.search_places(
            latitude=48.8584,
            longitude=2.2945,
            categories=["catering.restaurant", "catering.cafe"],
            radius=1000,
        )

    assert result == {"type": "FeatureCollection", "features": []}
    assert captured_path == "/v2/places"
    assert captured["apiKey"] == "test-key"
    assert captured["categories"] == "catering.restaurant,catering.cafe"
    assert captured["filter"] == "circle:2.2945,48.8584,1000"


@pytest.mark.asyncio
async def test_search_places_accepts_string_categories() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"type": "FeatureCollection", "features": []})

    async with make_client(handler) as client:
        await client.search_places(
            latitude=48.8584,
            longitude=2.2945,
            categories="tourism.attraction",
            radius=500,
        )

    assert captured["categories"] == "tourism.attraction"


@pytest.mark.asyncio
async def test_api_level_error_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": "Invalid API key"})

    async with make_client(handler) as client:
        with pytest.raises(GeoapifyError, match="Invalid API key"):
            await client.geocode("Eiffel Tower, Paris")


@pytest.mark.asyncio
async def test_http_error_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Unauthorized"})

    async with make_client(handler) as client:
        with pytest.raises(GeoapifyError, match="HTTP 401"):
            await client.search_places(
                latitude=48.8584,
                longitude=2.2945,
                categories="tourism.attraction",
                radius=500,
            )


@pytest.mark.asyncio
async def test_invalid_json_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    async with make_client(handler) as client:
        with pytest.raises(GeoapifyError, match="invalid JSON"):
            await client.geocode("Eiffel Tower, Paris")


@pytest.mark.asyncio
async def test_timeout_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out")

    async with make_client(handler) as client:
        with pytest.raises(GeoapifyError):
            await client.geocode("Eiffel Tower, Paris")


def test_missing_api_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEOAPIFY_API_KEY", raising=False)

    with pytest.raises(GeoapifyError, match="GEOAPIFY_API_KEY"):
        GeoapifyClient(settings=Settings(_env_file=None))


def test_api_key_argument_overrides_settings() -> None:
    client = GeoapifyClient(api_key="explicit-key")

    assert client._api_key == "explicit-key"
