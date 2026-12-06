"""Tests for the Geoapify integration."""

from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager

import httpx
import pytest

from travel_agent.config import Settings
from travel_agent.integrations.geoapify import GeoapifyClient, GeoapifyError
from travel_agent.integrations.geoapify.categories import (
    MUSEUM_CATEGORY,
    SUPPORTED_CATEGORIES,
)

Handler = Callable[[httpx.Request], httpx.Response]


@asynccontextmanager
async def make_client(handler: Handler) -> AsyncGenerator[GeoapifyClient]:
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        yield GeoapifyClient(api_key="test-key", client=http_client)


def _ok_response() -> httpx.Response:
    return httpx.Response(200, json={"type": "FeatureCollection", "features": []})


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
            categories=["tourism.attraction", "catering.restaurant"],
            radius=1000,
        )

    assert result == {"type": "FeatureCollection", "features": []}
    assert captured_path == "/v2/places"
    assert captured["apiKey"] == "test-key"
    assert captured["categories"] == "tourism.attraction,catering.restaurant"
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
async def test_search_places_forwards_limit() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return _ok_response()

    async with make_client(handler) as client:
        await client.search_places(
            latitude=48.8584,
            longitude=2.2945,
            categories="tourism.attraction",
            radius=500,
            limit=40,
        )

    assert captured["limit"] == "40"


@pytest.mark.asyncio
async def test_search_places_clamps_limit_to_api_range() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return _ok_response()

    async with make_client(handler) as client:
        await client.search_places(
            latitude=48.8584,
            longitude=2.2945,
            categories="tourism.attraction",
            radius=500,
            limit=10_000,
        )

    assert captured["limit"] == "500"


@pytest.mark.asyncio
async def test_search_places_omits_limit_when_not_given() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return _ok_response()

    async with make_client(handler) as client:
        await client.search_places(
            latitude=48.8584,
            longitude=2.2945,
            categories="tourism.attraction",
            radius=500,
        )

    assert "limit" not in captured


@pytest.mark.asyncio
async def test_valid_museum_category_is_accepted_and_sent() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return _ok_response()

    async with make_client(handler) as client:
        result = await client.search_places(
            latitude=48.8584,
            longitude=2.2945,
            categories=MUSEUM_CATEGORY,
            radius=500,
        )

    assert result == {"type": "FeatureCollection", "features": []}
    assert captured["categories"] == MUSEUM_CATEGORY


@pytest.mark.asyncio
@pytest.mark.parametrize("category", sorted(SUPPORTED_CATEGORIES))
async def test_supported_categories_are_accepted(category: str) -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return _ok_response()

    async with make_client(handler) as client:
        await client.search_places(
            latitude=48.8584,
            longitude=2.2945,
            categories=category,
            radius=500,
        )

    assert captured["categories"] == category


@pytest.mark.asyncio
async def test_unknown_category_rejected_before_request() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return _ok_response()

    async with make_client(handler) as client:
        with pytest.raises(GeoapifyError, match="Unsupported Geoapify categories"):
            await client.search_places(
                latitude=48.8584,
                longitude=2.2945,
                categories="made.up.category",
                radius=500,
            )

    assert calls == []


@pytest.mark.asyncio
async def test_mixed_valid_and_invalid_categories_rejected_before_request() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return _ok_response()

    async with make_client(handler) as client:
        with pytest.raises(GeoapifyError, match="made.up.category"):
            await client.search_places(
                latitude=48.8584,
                longitude=2.2945,
                categories=[MUSEUM_CATEGORY, "made.up.category"],
                radius=500,
            )

    assert calls == []


@pytest.mark.asyncio
async def test_empty_categories_are_rejected() -> None:
    async with make_client(lambda _: _ok_response()) as client:
        with pytest.raises(GeoapifyError, match="No Geoapify categories"):
            await client.search_places(
                latitude=48.8584,
                longitude=2.2945,
                categories=" , ",
                radius=500,
            )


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


@pytest.mark.asyncio
async def test_place_details_sends_id() -> None:
    captured: dict[str, str] = {}
    captured_path = ""

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_path
        captured_path = request.url.path
        captured.update(dict(request.url.params))
        return _ok_response()

    async with make_client(handler) as client:
        result = await client.place_details("abc123")

    assert result == {"type": "FeatureCollection", "features": []}
    assert captured_path == "/v2/place-details"
    assert captured["apiKey"] == "test-key"
    assert captured["id"] == "abc123"


@pytest.mark.asyncio
async def test_place_details_rejects_empty_id_before_request() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return _ok_response()

    async with make_client(handler) as client:
        with pytest.raises(GeoapifyError, match="place id"):
            await client.place_details("   ")

    assert calls == []


@pytest.mark.asyncio
async def test_autocomplete_cities_sends_expected_params() -> None:
    captured: dict[str, str] = {}
    captured_path = ""

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_path
        captured_path = request.url.path
        captured.update(dict(request.url.params))
        return _ok_response()

    async with make_client(handler) as client:
        result = await client.autocomplete_cities("Paris", limit=3)

    assert result == {"type": "FeatureCollection", "features": []}
    assert captured_path == "/v1/geocode/autocomplete"
    assert captured["apiKey"] == "test-key"
    assert captured["text"] == "Paris"
    assert captured["type"] == "city"
    assert captured["limit"] == "3"


@pytest.mark.asyncio
async def test_autocomplete_cities_strips_text() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return _ok_response()

    async with make_client(handler) as client:
        await client.autocomplete_cities("  Paris  ")

    assert captured["text"] == "Paris"


@pytest.mark.asyncio
async def test_autocomplete_cities_caps_limit() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(request.url.params))
        return _ok_response()

    async with make_client(handler) as client:
        await client.autocomplete_cities("Paris", limit=10_000)

    assert captured["limit"] == "5"


@pytest.mark.asyncio
async def test_autocomplete_cities_rejects_empty_text_before_request() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return _ok_response()

    async with make_client(handler) as client:
        with pytest.raises(GeoapifyError, match="autocomplete text"):
            await client.autocomplete_cities("   ")

    assert calls == []
