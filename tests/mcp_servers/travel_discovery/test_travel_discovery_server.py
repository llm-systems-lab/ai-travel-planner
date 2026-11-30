"""Tests for the Travel Discovery MCP server."""

from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from mcp.server.mcpserver import Context

from travel_agent.integrations.geoapify import AIRPORT_CATEGORY, GeoapifyError
from travel_agent.mcp_servers.travel_discovery.server import (
    airport_from_feature,
    airports_from_response,
    geocode,
    search_airports,
    search_attractions,
    search_places,
    search_restaurants,
    server,
    valid_iata_codes,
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
    names = {tool.name for tool in await server.list_tools()}

    assert names == {
        "geocode",
        "search_attractions",
        "search_restaurants",
        "search_places",
        "search_airports",
    }


@pytest.mark.asyncio
async def test_tool_schemas_exclude_context() -> None:
    for tool in await server.list_tools():
        assert "ctx" not in tool.input_schema.get("properties", {})


@pytest.mark.asyncio
async def test_geocode_calls_client() -> None:
    client = AsyncMock()
    client.geocode.return_value = {"features": []}
    ctx = _context(client)

    result = await geocode(ctx=ctx, address="Eiffel Tower, Paris")

    assert result == {"features": []}
    client.geocode.assert_awaited_once_with("Eiffel Tower, Paris")


@pytest.mark.asyncio
async def test_search_attractions_calls_client() -> None:
    client = AsyncMock()
    client.search_places.return_value = {"features": []}
    ctx = _context(client)

    result = await search_attractions(
        ctx=ctx, latitude=48.8584, longitude=2.2945, radius=1000
    )

    assert result == {"features": []}
    client.search_places.assert_awaited_once_with(
        48.8584, 2.2945, ("tourism.attraction",), 1000
    )


@pytest.mark.asyncio
async def test_search_restaurants_calls_client() -> None:
    client = AsyncMock()
    client.search_places.return_value = {"features": []}
    ctx = _context(client)

    result = await search_restaurants(
        ctx=ctx, latitude=48.8584, longitude=2.2945, radius=500
    )

    assert result == {"features": []}
    client.search_places.assert_awaited_once_with(
        48.8584, 2.2945, ("catering.restaurant",), 500
    )


@pytest.mark.asyncio
async def test_search_places_forwards_categories() -> None:
    client = AsyncMock()
    client.search_places.return_value = {"features": []}
    ctx = _context(client)

    result = await search_places(
        ctx=ctx,
        latitude=48.8584,
        longitude=2.2945,
        categories=["catering.cafe", "catering.bar"],
        radius=750,
    )

    assert result == {"features": []}
    client.search_places.assert_awaited_once_with(
        48.8584, 2.2945, ["catering.cafe", "catering.bar"], 750
    )


@pytest.mark.asyncio
async def test_geocode_error_is_wrapped() -> None:
    client = AsyncMock()
    client.geocode.side_effect = GeoapifyError("Geoapify returned HTTP 401.")
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Geocoding failed"):
        await geocode(ctx=ctx, address="Eiffel Tower, Paris")


@pytest.mark.asyncio
async def test_search_places_error_is_wrapped() -> None:
    client = AsyncMock()
    client.search_places.side_effect = GeoapifyError("Geoapify error: bad category")
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Place search failed"):
        await search_places(
            ctx=ctx,
            latitude=1.0,
            longitude=2.0,
            categories="tourism.attraction",
            radius=100,
        )


def _airport_feature(
    name: str = "Heathrow Airport",
    *,
    iata: Any = "LHR",
    lat: Any = 51.4700,
    lon: Any = -0.4543,
    raw: Any = None,
) -> dict[str, Any]:
    properties: dict[str, Any] = {"name": name, "lat": lat, "lon": lon}
    if iata is not None:
        properties["iata_code"] = iata
    if raw is not None:
        properties["datasource"] = {"raw": raw}
    return {"type": "Feature", "properties": properties}


def test_airport_from_feature_maps_fields() -> None:
    airport = airport_from_feature(_airport_feature())

    assert airport == {
        "name": "Heathrow Airport",
        "iata": "LHR",
        "address": None,
        "latitude": 51.47,
        "longitude": -0.4543,
    }


def test_airport_from_feature_reads_iata_from_datasource() -> None:
    airport = airport_from_feature(
        _airport_feature(iata=None, raw={"iata_code_iata": "lhr"})
    )

    assert airport is not None
    assert airport["iata"] == "LHR"


def test_airport_from_feature_skips_malformed() -> None:
    assert airport_from_feature("not-a-dict") is None
    assert airport_from_feature({"properties": None}) is None
    assert airport_from_feature(_airport_feature(name="")) is None
    assert airport_from_feature(_airport_feature(lat=None)) is None


def test_valid_iata_codes_deduplicates_and_ignores_invalid() -> None:
    airports = [
        {"iata": "LHR"},
        {"iata": "lhr"},
        {"iata": None},
        {"iata": "TOOLONG"},
        {"iata": "LGW"},
    ]

    assert valid_iata_codes(airports) == ["LHR", "LGW"]


def test_airports_from_response_handles_no_features() -> None:
    assert airports_from_response({}) == []
    assert airports_from_response({"features": "nope"}) == []


@pytest.mark.asyncio
async def test_search_airports_calls_client_with_default_radius() -> None:
    client = AsyncMock()
    client.search_places.return_value = {
        "features": [_airport_feature(name="Heathrow Airport", iata="LHR")]
    }
    ctx = _context(client)

    result = await search_airports(ctx=ctx, latitude=51.5, longitude=-0.1)

    client.search_places.assert_awaited_once_with(51.5, -0.1, AIRPORT_CATEGORY, 50_000)
    assert result["iata_codes"] == ["LHR"]
    assert result["airports"][0]["name"] == "Heathrow Airport"


@pytest.mark.asyncio
async def test_search_airports_honours_explicit_radius() -> None:
    client = AsyncMock()
    client.search_places.return_value = {"features": []}
    ctx = _context(client)

    await search_airports(ctx=ctx, latitude=1.0, longitude=2.0, radius=7500)

    client.search_places.assert_awaited_once_with(1.0, 2.0, AIRPORT_CATEGORY, 7500)


@pytest.mark.asyncio
async def test_search_airports_returns_multiple_codes() -> None:
    client = AsyncMock()
    client.search_places.return_value = {
        "features": [
            _airport_feature(name="Heathrow", iata="LHR"),
            _airport_feature(name="Gatwick", iata="LGW"),
            _airport_feature(name="No Code Airport", iata=None),
        ]
    }
    ctx = _context(client)

    result = await search_airports(ctx=ctx, latitude=51.5, longitude=-0.1)

    assert result["iata_codes"] == ["LHR", "LGW"]
    assert len(result["airports"]) == 3


@pytest.mark.asyncio
async def test_search_airports_error_is_wrapped() -> None:
    client = AsyncMock()
    client.search_places.side_effect = GeoapifyError("Geoapify returned HTTP 400.")
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Airport search failed"):
        await search_airports(ctx=ctx, latitude=1.0, longitude=2.0)


@pytest.mark.asyncio
async def test_search_airports_logs_discovery(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = AsyncMock()
    client.search_places.return_value = {
        "features": [
            _airport_feature(name="Lotnisko Chopina", iata="WAW"),
            _airport_feature(name="Modlin", iata="WMI"),
            _airport_feature(name="No Code Airport", iata=None),
        ]
    }
    ctx = _context(client)

    with caplog.at_level(
        "INFO", logger="travel_agent.mcp_servers.travel_discovery.server"
    ):
        result = await search_airports(
            ctx=ctx, latitude=52.23, longitude=21.0, city="Warsaw"
        )

    messages = [record.getMessage() for record in caplog.records]
    assert any(
        "Airport discovery for Warsaw: 3 airports found" in message
        and "['WAW', 'WMI']" in message
        for message in messages
    )
    assert result["iata_codes"] == ["WAW", "WMI"]
