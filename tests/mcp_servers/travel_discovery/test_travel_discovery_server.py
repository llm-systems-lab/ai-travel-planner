"""Tests for the Travel Discovery MCP server."""

from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from mcp.server.mcpserver import Context

from travel_agent.integrations.geoapify import AIRPORT_CATEGORY, GeoapifyError
from travel_agent.mcp_servers.travel_discovery.server import (
    AIRPORT_SEARCH_LIMIT,
    AIRPORT_SEARCH_RADIUS_METERS,
    DEFAULT_PLACES_LIMIT,
    MAX_AIRPORT_CODES,
    MAX_PLACE_SEARCH_RADIUS_METERS,
    MAX_PLACES_LIMIT,
    PLACE_SEARCH_RADIUS_METERS,
    airport_from_feature,
    airports_from_response,
    geocode,
    search_airports,
    search_places,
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
        limit=40,
    )

    assert result == {"features": []}
    client.search_places.assert_awaited_once_with(
        48.8584, 2.2945, ["catering.cafe", "catering.bar"], 750, 40
    )


@pytest.mark.asyncio
async def test_search_places_uses_wide_default_radius_and_limit() -> None:
    client = AsyncMock()
    client.search_places.return_value = {"features": []}
    ctx = _context(client)

    await search_places(
        ctx=ctx,
        latitude=48.8584,
        longitude=2.2945,
        categories="tourism.attraction",
    )

    client.search_places.assert_awaited_once_with(
        48.8584,
        2.2945,
        "tourism.attraction",
        PLACE_SEARCH_RADIUS_METERS,
        DEFAULT_PLACES_LIMIT,
    )
    assert PLACE_SEARCH_RADIUS_METERS > 5_000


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
async def test_search_airports_uses_fixed_radius_for_warsaw() -> None:
    client = AsyncMock()
    client.search_places.return_value = {
        "features": [_airport_feature(name="Warsaw Chopin Airport", iata="WAW")]
    }
    ctx = _context(client)

    result = await search_airports(
        ctx=ctx, latitude=52.2297, longitude=21.0122, city="Warsaw"
    )

    client.search_places.assert_awaited_once_with(
        52.2297,
        21.0122,
        AIRPORT_CATEGORY,
        AIRPORT_SEARCH_RADIUS_METERS,
        limit=AIRPORT_SEARCH_LIMIT,
    )
    assert result["iata_codes"] == ["WAW"]


@pytest.mark.asyncio
async def test_search_airports_uses_fixed_radius_for_london() -> None:
    client = AsyncMock()
    client.search_places.return_value = {
        "features": [_airport_feature(name="Heathrow Airport", iata="LHR")]
    }
    ctx = _context(client)

    result = await search_airports(
        ctx=ctx, latitude=51.5074, longitude=-0.1278, city="London"
    )

    client.search_places.assert_awaited_once_with(
        51.5074,
        -0.1278,
        AIRPORT_CATEGORY,
        AIRPORT_SEARCH_RADIUS_METERS,
        limit=AIRPORT_SEARCH_LIMIT,
    )
    assert result["iata_codes"] == ["LHR"]
    assert result["airports"][0]["name"] == "Heathrow Airport"


@pytest.mark.asyncio
async def test_search_airports_uses_wide_radius_and_explicit_limit() -> None:
    """A wider radius must be paired with an explicit Geoapify page size.

    The default 20-result Geoapify page could truncate a wide radius before the
    nearest-first ranking runs, so ``search_airports`` must forward an explicit
    ``limit`` alongside the 100 km radius.
    """
    client = AsyncMock()
    client.search_places.return_value = {
        "features": [_airport_feature(name="Charles de Gaulle", iata="CDG")]
    }
    ctx = _context(client)

    result = await search_airports(
        ctx=ctx, latitude=48.8566, longitude=2.3522, city="Paris"
    )

    client.search_places.assert_awaited_once_with(
        48.8566,
        2.3522,
        AIRPORT_CATEGORY,
        100_000,
        limit=50,
    )
    assert AIRPORT_SEARCH_RADIUS_METERS == 100_000
    assert AIRPORT_SEARCH_LIMIT == 50
    assert result["iata_codes"] == ["CDG"]


@pytest.mark.asyncio
async def test_search_airports_schema_hides_radius() -> None:
    tools = {tool.name: tool for tool in await server.list_tools()}
    tool = tools["search_airports"]

    properties = tool.input_schema.get("properties", {})
    assert "radius" not in properties
    assert set(properties) == {"latitude", "longitude", "city"}
    assert "100 km" in (tool.description or "")
    assert AIRPORT_SEARCH_RADIUS_METERS == 100_000


@pytest.mark.asyncio
async def test_search_airports_radius_cannot_be_overridden() -> None:
    client = AsyncMock()
    client.search_places.return_value = {"features": []}
    ctx = _context(client)

    with pytest.raises(TypeError):
        await search_airports(ctx=ctx, latitude=1.0, longitude=2.0, radius=100_000)

    client.search_places.assert_not_awaited()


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


def _origin_airport(index: int) -> dict[str, Any]:
    """Build an airport ``index`` steps north of the origin with a unique code."""
    return _airport_feature(
        name=f"Airport {index}",
        iata=f"A{chr(ord('A') + index)}A",
        lat=index * 0.1,
        lon=0.0,
    )


@pytest.mark.asyncio
async def test_search_airports_caps_discovery_at_ten() -> None:
    codes = [f"A{chr(ord('A') + index)}A" for index in range(15)]
    client = AsyncMock()
    client.search_places.return_value = {
        "features": [_origin_airport(index) for index in range(15)]
    }
    ctx = _context(client)

    result = await search_airports(ctx=ctx, latitude=0.0, longitude=0.0)

    assert len(result["iata_codes"]) == MAX_AIRPORT_CODES
    assert len(result["airports"]) == MAX_AIRPORT_CODES
    assert result["iata_codes"] == codes[:MAX_AIRPORT_CODES]


@pytest.mark.asyncio
async def test_search_airports_returns_all_when_fewer_than_ten() -> None:
    client = AsyncMock()
    client.search_places.return_value = {
        "features": [_origin_airport(index) for index in range(3)]
    }
    ctx = _context(client)

    result = await search_airports(ctx=ctx, latitude=0.0, longitude=0.0)

    assert result["iata_codes"] == ["AAA", "ABA", "ACA"]
    assert len(result["airports"]) == 3


@pytest.mark.asyncio
async def test_search_airports_deduplicates_and_skips_missing_codes() -> None:
    client = AsyncMock()
    client.search_places.return_value = {
        "features": [
            _airport_feature(name="First", iata="LHR", lat=0.05, lon=0.0),
            _airport_feature(name="Duplicate", iata="LHR", lat=0.06, lon=0.0),
            _airport_feature(name="No Code", iata=None, lat=0.01, lon=0.0),
            _airport_feature(name="Second", iata="WAW", lat=0.2, lon=0.0),
        ]
    }
    ctx = _context(client)

    result = await search_airports(ctx=ctx, latitude=0.0, longitude=0.0)

    assert result["iata_codes"] == ["LHR", "WAW"]
    assert len(result["airports"]) == 4


@pytest.mark.asyncio
async def test_search_airports_prioritizes_coded_then_nearest() -> None:
    client = AsyncMock()
    client.search_places.return_value = {
        "features": [
            _airport_feature(name="Near Uncoded", iata=None, lat=0.01, lon=0.0),
            _airport_feature(name="Far Coded", iata="BBB", lat=0.5, lon=0.0),
            _airport_feature(name="Nearest Coded", iata="AAA", lat=0.05, lon=0.0),
        ]
    }
    ctx = _context(client)

    result = await search_airports(ctx=ctx, latitude=0.0, longitude=0.0)

    assert [airport["name"] for airport in result["airports"]] == [
        "Nearest Coded",
        "Far Coded",
        "Near Uncoded",
    ]
    assert result["iata_codes"] == ["AAA", "BBB"]


@pytest.mark.asyncio
async def test_search_airports_ordering_is_deterministic() -> None:
    far = _airport_feature(name="Far", iata="AAA", lat=0.5, lon=0.0)
    near = _airport_feature(name="Near", iata="BBB", lat=0.05, lon=0.0)

    async def ranked(features: list[dict[str, Any]]) -> list[str]:
        client = AsyncMock()
        client.search_places.return_value = {"features": features}
        result = await search_airports(
            ctx=_context(client), latitude=0.0, longitude=0.0
        )
        return [airport["name"] for airport in result["airports"]]

    assert await ranked([far, near]) == ["Near", "Far"]
    assert await ranked([near, far]) == ["Near", "Far"]


@pytest.mark.asyncio
async def test_search_airports_limits_departure_and_arrival_independently() -> None:
    client = AsyncMock()
    client.search_places.side_effect = [
        {"features": [_origin_airport(index) for index in range(12)]},
        {
            "features": [
                _airport_feature(name="Heathrow", iata="LHR", lat=0.02, lon=0.0)
            ]
        },
    ]
    ctx = _context(client)

    departure = await search_airports(
        ctx=ctx, latitude=0.0, longitude=0.0, city="Origin"
    )
    arrival = await search_airports(
        ctx=ctx, latitude=0.0, longitude=0.0, city="Destination"
    )

    assert len(departure["iata_codes"]) == MAX_AIRPORT_CODES
    assert arrival["iata_codes"] == ["LHR"]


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


def _place_feature_with_metadata() -> dict[str, Any]:
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [2.2945, 48.8584]},
        "properties": {
            "name": "Eiffel Tower",
            "name:en": "Eiffel Tower",
            "alt_name": "Tour Eiffel",
            "categories": ["tourism.attraction"],
            "lat": 48.8584,
            "lon": 2.2945,
            "place_id": "abc",
            "datasource": {"sourcename": "openstreetmap"},
            "rank": {"importance": 0.9},
            "bbox": [2.29, 48.85, 2.30, 48.86],
        },
    }


@pytest.mark.asyncio
async def test_search_places_prunes_features_to_required_fields() -> None:
    client = AsyncMock()
    client.search_places.return_value = {
        "type": "FeatureCollection",
        "features": [_place_feature_with_metadata()],
    }
    ctx = _context(client)

    result = await search_places(
        ctx=ctx,
        latitude=48.8584,
        longitude=2.2945,
        categories="tourism.attraction",
        radius=1000,
    )

    assert result["type"] == "FeatureCollection"
    assert len(result["features"]) == 1
    feature = result["features"][0]
    assert set(feature) == {"properties"}
    assert feature["properties"] == {
        "name": "Eiffel Tower",
        "categories": ["tourism.attraction"],
        "lat": 48.8584,
        "lon": 2.2945,
        "place_id": "abc",
    }


@pytest.mark.asyncio
async def test_geocode_returns_first_feature_only() -> None:
    client = AsyncMock()
    client.geocode.return_value = {
        "type": "FeatureCollection",
        "features": [
            {
                "geometry": {"type": "Point", "coordinates": [2.2945, 48.8584]},
                "properties": {
                    "name": "Paris",
                    "lat": 48.8584,
                    "lon": 2.2945,
                    "formatted": "Paris, France",
                    "country": "France",
                    "datasource": {"sourcename": "openstreetmap"},
                },
            },
            {"properties": {"name": "Second", "lat": 1.0, "lon": 2.0}},
        ],
    }
    ctx = _context(client)

    result = await geocode(ctx=ctx, address="Paris")

    assert len(result["features"]) == 1
    assert result["features"][0]["properties"] == {
        "name": "Paris",
        "lat": 48.8584,
        "lon": 2.2945,
        "formatted": "Paris, France",
    }


@pytest.mark.asyncio
async def test_search_places_accepts_boundary_arguments() -> None:
    client = AsyncMock()
    client.search_places.return_value = {"features": []}
    ctx = _context(client)

    await search_places(
        ctx=ctx,
        latitude=90.0,
        longitude=180.0,
        categories="tourism.attraction",
        radius=MAX_PLACE_SEARCH_RADIUS_METERS,
        limit=MAX_PLACES_LIMIT,
    )

    client.search_places.assert_awaited_once_with(
        90.0,
        180.0,
        "tourism.attraction",
        MAX_PLACE_SEARCH_RADIUS_METERS,
        MAX_PLACES_LIMIT,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("latitude", [90.1, -90.5, 1000.0])
async def test_search_places_rejects_out_of_range_latitude(latitude: float) -> None:
    client = AsyncMock()
    ctx = _context(client)

    with pytest.raises(ValueError, match="latitude"):
        await search_places(
            ctx=ctx,
            latitude=latitude,
            longitude=2.0,
            categories="tourism.attraction",
        )

    client.search_places.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("longitude", [180.1, -180.5, 999.0])
async def test_search_places_rejects_out_of_range_longitude(longitude: float) -> None:
    client = AsyncMock()
    ctx = _context(client)

    with pytest.raises(ValueError, match="longitude"):
        await search_places(
            ctx=ctx,
            latitude=48.0,
            longitude=longitude,
            categories="tourism.attraction",
        )

    client.search_places.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("radius", [0, -1, MAX_PLACE_SEARCH_RADIUS_METERS + 1])
async def test_search_places_rejects_out_of_range_radius(radius: int) -> None:
    client = AsyncMock()
    ctx = _context(client)

    with pytest.raises(ValueError, match="radius"):
        await search_places(
            ctx=ctx,
            latitude=48.0,
            longitude=2.0,
            categories="tourism.attraction",
            radius=radius,
        )

    client.search_places.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [0, -5, MAX_PLACES_LIMIT + 1])
async def test_search_places_rejects_out_of_range_limit(limit: int) -> None:
    client = AsyncMock()
    ctx = _context(client)

    with pytest.raises(ValueError, match="limit"):
        await search_places(
            ctx=ctx,
            latitude=48.0,
            longitude=2.0,
            categories="tourism.attraction",
            limit=limit,
        )

    client.search_places.assert_not_awaited()


@pytest.mark.asyncio
async def test_search_airports_rejects_out_of_range_coordinates() -> None:
    client = AsyncMock()
    ctx = _context(client)

    with pytest.raises(ValueError, match="latitude"):
        await search_airports(ctx=ctx, latitude=100.0, longitude=2.0)

    client.search_places.assert_not_awaited()
