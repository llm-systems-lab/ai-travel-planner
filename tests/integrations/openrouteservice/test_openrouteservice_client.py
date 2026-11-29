"""Tests for the OpenRouteService integration."""

import json
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager

import httpx
import pytest

from travel_agent.config import Settings
from travel_agent.integrations.openrouteservice import (
    OpenRouteServiceClient,
    OpenRouteServiceError,
)

Handler = Callable[[httpx.Request], httpx.Response]


@asynccontextmanager
async def make_client(handler: Handler) -> AsyncGenerator[OpenRouteServiceClient]:
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        yield OpenRouteServiceClient(api_key="test-key", client=http_client)


@pytest.mark.asyncio
async def test_get_directions_sends_expected_request() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"routes": []})

    async with make_client(handler) as client:
        result = await client.get_directions(
            [[8.681495, 49.41461], [8.687872, 49.420318]]
        )

    assert result == {"routes": []}
    assert captured["method"] == "POST"
    assert captured["path"] == "/openrouteservice/v2/directions/driving-car/json"
    assert captured["auth"] == "test-key"
    assert captured["body"] == {
        "coordinates": [[8.681495, 49.41461], [8.687872, 49.420318]]
    }


@pytest.mark.asyncio
async def test_get_directions_forwards_extra_params() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"routes": []})

    async with make_client(handler) as client:
        await client.get_directions(
            [[8.681495, 49.41461], [8.687872, 49.420318]],
            profile="cycling-regular",
            instructions=False,
        )

    assert captured["path"] == "/openrouteservice/v2/directions/cycling-regular/json"
    assert captured["body"] == {
        "coordinates": [[8.681495, 49.41461], [8.687872, 49.420318]],
        "instructions": False,
    }


@pytest.mark.asyncio
async def test_get_distance_matrix_sends_expected_request() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"durations": [], "distances": []})

    async with make_client(handler) as client:
        result = await client.get_distance_matrix(
            [[8.681495, 49.41461], [8.687872, 49.420318]],
            metrics=["distance", "duration"],
        )

    assert result == {"durations": [], "distances": []}
    assert captured["method"] == "POST"
    assert captured["path"] == "/openrouteservice/v2/matrix/driving-car"
    assert captured["auth"] == "test-key"
    assert captured["body"] == {
        "locations": [[8.681495, 49.41461], [8.687872, 49.420318]],
        "metrics": ["distance", "duration"],
    }


@pytest.mark.asyncio
async def test_api_level_error_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"error": {"code": 2010, "message": "Invalid coordinates"}},
        )

    async with make_client(handler) as client:
        with pytest.raises(OpenRouteServiceError, match="Invalid coordinates"):
            await client.get_directions([[8.681495, 49.41461]])


@pytest.mark.asyncio
async def test_http_error_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "Unauthorized"})

    async with make_client(handler) as client:
        with pytest.raises(OpenRouteServiceError, match="HTTP 401"):
            await client.get_distance_matrix([[8.681495, 49.41461]])


@pytest.mark.asyncio
async def test_invalid_json_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    async with make_client(handler) as client:
        with pytest.raises(OpenRouteServiceError, match="invalid JSON"):
            await client.get_directions([[8.681495, 49.41461]])


@pytest.mark.asyncio
async def test_timeout_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out")

    async with make_client(handler) as client:
        with pytest.raises(OpenRouteServiceError):
            await client.get_directions([[8.681495, 49.41461]])


def test_missing_api_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTESERVICE_API_KEY", raising=False)

    with pytest.raises(OpenRouteServiceError, match="OPENROUTESERVICE_API_KEY"):
        OpenRouteServiceClient(settings=Settings(_env_file=None))


def test_api_key_argument_overrides_settings() -> None:
    client = OpenRouteServiceClient(api_key="explicit-key")

    assert client._api_key == "explicit-key"
