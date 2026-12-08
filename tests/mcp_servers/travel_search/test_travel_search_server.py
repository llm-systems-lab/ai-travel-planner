"""Tests for the Travel Search MCP server."""

import json
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import ToolMessage
from mcp.server.mcpserver import Context

from travel_agent.hotels import STATUS_FAILED, STATUS_NO_RESULTS, extract_hotels
from travel_agent.integrations.serpapi import SerpApiError
from travel_agent.mcp_servers.travel_search.server import (
    search_flights,
    search_hotels,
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
async def test_tools_are_registered() -> None:
    tools = await server.list_tools()
    names = {tool.name for tool in tools}

    assert names == {"search_flights", "search_hotels"}


@pytest.mark.asyncio
async def test_tool_schemas_exclude_context() -> None:
    tools = {tool.name: tool for tool in await server.list_tools()}

    for tool in tools.values():
        assert "ctx" not in tool.input_schema.get("properties", {})


@pytest.mark.asyncio
async def test_search_flights_calls_client() -> None:
    client = AsyncMock()
    client.search_flights.return_value = {"best_flights": []}
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-20",
        ctx=ctx,
    )

    assert result["best_flights"] == []
    assert result["return_status"] == "missing_token"
    assert result["requested_currency"] is None
    client.search_flights.assert_awaited_once_with(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-20",
        type=2,
    )


@pytest.mark.asyncio
async def test_search_flights_omits_return_date() -> None:
    client = AsyncMock()
    client.search_flights.return_value = {"best_flights": []}
    ctx = _context(client)

    await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        ctx=ctx,
    )

    client.search_flights.assert_awaited_once_with(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date=None,
        type=2,
    )


@pytest.mark.asyncio
async def test_search_flights_forwards_comma_separated_airport_codes() -> None:
    client = AsyncMock()
    client.search_flights.return_value = {"best_flights": []}
    ctx = _context(client)

    await search_flights(
        departure_id="LHR,LGW,STN",
        arrival_id="CDG,ORY",
        outbound_date="2026-12-15",
        ctx=ctx,
    )

    # Multiple discovered airports are forwarded in a single search, unchanged.
    client.search_flights.assert_awaited_once_with(
        departure_id="LHR,LGW,STN",
        arrival_id="CDG,ORY",
        outbound_date="2026-12-15",
        return_date=None,
        type=2,
    )


@pytest.mark.asyncio
async def test_search_hotels_calls_client() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {"properties": []}
    ctx = _context(client)

    result = await search_hotels(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        ctx=ctx,
    )

    assert result == {"hotels": []}
    client.search_hotels.assert_awaited_once_with(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
    )


@pytest.mark.asyncio
async def test_search_flights_forwards_departure_token() -> None:
    client = AsyncMock()
    client.search_flights.return_value = {"best_flights": []}
    ctx = _context(client)

    await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-18",
        departure_token="outbound-token-123",
        ctx=ctx,
    )

    assert (
        client.search_flights.await_args.kwargs["departure_token"]
        == "outbound-token-123"
    )


@pytest.mark.asyncio
async def test_search_flights_error_is_wrapped() -> None:
    client = AsyncMock()
    client.search_flights.side_effect = SerpApiError("SerpApi returned HTTP 401.")
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Flight search failed"):
        await search_flights(
            departure_id="WAW",
            arrival_id="LHR",
            outbound_date="2026-12-15",
            ctx=ctx,
        )


@pytest.mark.asyncio
async def test_search_flights_no_results_returns_structured_response() -> None:
    client = AsyncMock()
    client.search_flights.side_effect = SerpApiError(
        "SerpApi error: Google Flights hasn't returned any results for this query."
    )
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        ctx=ctx,
    )

    assert result == {
        "status": "no_results",
        "flights": [],
        "message": (
            "No flights were found for this search. "
            "Do not repeat the same flight search. "
            "Continue with hotel search."
        ),
    }

    # A valid no-results response must not trigger repeated searches.
    client.search_flights.assert_awaited_once()


@pytest.mark.asyncio
async def test_search_hotels_error_is_wrapped() -> None:
    client = AsyncMock()
    client.search_hotels.side_effect = SerpApiError("SerpApi error: Invalid API key")
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Hotel search failed"):
        await search_hotels(
            q="hotels in Paris",
            check_in_date="2026-12-15",
            check_out_date="2026-12-20",
            ctx=ctx,
        )


def _flight_leg(
    dep: str = "WAW",
    arr: str = "LHR",
    dep_time: str = "2026-12-15 08:00",
    arr_time: str = "2026-12-15 11:00",
) -> dict[str, Any]:
    return {
        "departure_airport": {"id": dep, "time": dep_time},
        "arrival_airport": {"id": arr, "time": arr_time},
        "airline": "LOT",
        "flight_number": "LO 123",
        "duration": 180,
    }


def _outbound(*, token: str | None = "tok-1") -> dict[str, Any]:
    option: dict[str, Any] = {
        "flights": [_flight_leg()],
        "total_duration": 180,
        "price": 500,
    }
    if token is not None:
        option["departure_token"] = token
    return {"best_flights": [option], "other_flights": []}


def _return_option() -> dict[str, Any]:
    return {
        "flights": [
            _flight_leg(
                dep="LHR",
                arr="WAW",
                dep_time="2026-12-17 17:00",
                arr_time="2026-12-17 20:00",
            )
        ],
        "total_duration": 180,
        "price": 500,
        "booking_token": "book-1",
    }


@pytest.mark.asyncio
async def test_search_flights_performs_round_trip_continuation() -> None:
    client = AsyncMock()
    client.search_flights.side_effect = [
        _outbound(),
        {"best_flights": [_return_option()], "other_flights": []},
    ]
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-17",
        currency="PLN",
        ctx=ctx,
    )

    assert client.search_flights.await_count == 2
    second = client.search_flights.await_args_list[1].kwargs
    assert second["departure_token"] == "tok-1"
    assert second["departure_id"] == "WAW"
    assert second["return_date"] == "2026-12-17"
    assert second["currency"] == "PLN"
    assert result["return_status"] == "available"
    assert result["return_option"]["flights"][0]["arrival_airport"]["id"] == "WAW"
    assert result["requested_currency"] == "PLN"


@pytest.mark.asyncio
async def test_search_flights_returns_every_continuation_option() -> None:
    client = AsyncMock()
    second = _return_option()
    second["flights"] = [
        _flight_leg(
            dep="LHR",
            arr="WAW",
            dep_time="2026-12-17 19:00",
            arr_time="2026-12-17 22:00",
        )
    ]
    client.search_flights.side_effect = [
        _outbound(),
        {"best_flights": [_return_option()], "other_flights": [second]},
    ]
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-17",
        ctx=ctx,
    )

    assert result["return_status"] == "available"
    assert len(result["return_options"]) == 2
    # The first is still exposed as ``return_option`` for compatibility.
    assert result["return_option"] == result["return_options"][0]
    # Unused provider fields are pruned from every return option.
    assert all("booking_token" not in option for option in result["return_options"])


@pytest.mark.asyncio
async def test_search_flights_missing_token_makes_single_call() -> None:
    client = AsyncMock()
    client.search_flights.return_value = _outbound(token=None)
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-17",
        ctx=ctx,
    )

    assert result["return_status"] == "missing_token"
    assert "return_option" not in result
    assert client.search_flights.await_count == 1


@pytest.mark.asyncio
async def test_search_flights_empty_continuation() -> None:
    client = AsyncMock()
    client.search_flights.side_effect = [
        _outbound(),
        {"best_flights": [], "other_flights": []},
    ]
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-17",
        ctx=ctx,
    )

    assert result["return_status"] == "empty"
    assert "return_option" not in result


@pytest.mark.asyncio
async def test_search_flights_continuation_no_results_is_empty() -> None:
    client = AsyncMock()
    client.search_flights.side_effect = [
        _outbound(),
        SerpApiError("Google Flights hasn't returned any results for this query."),
    ]
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-17",
        ctx=ctx,
    )

    assert result["return_status"] == "empty"


@pytest.mark.asyncio
async def test_search_flights_continuation_error_is_failed() -> None:
    client = AsyncMock()
    client.search_flights.side_effect = [
        _outbound(),
        SerpApiError("provider exploded"),
    ]
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-17",
        ctx=ctx,
    )

    assert result["return_status"] == "failed"


@pytest.mark.asyncio
async def test_search_flights_one_way_makes_single_call() -> None:
    client = AsyncMock()
    client.search_flights.return_value = _outbound()
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        ctx=ctx,
    )

    assert result["return_status"] == "one_way"
    assert client.search_flights.await_count == 1


@pytest.mark.asyncio
async def test_search_flights_explicit_token_returns_pruned_response() -> None:
    client = AsyncMock()
    continuation = {"best_flights": [_return_option()], "other_flights": []}
    client.search_flights.return_value = continuation
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-17",
        departure_token="tok-1",
        ctx=ctx,
    )

    option = result["best_flights"][0]
    assert option["flights"][0]["airline"] == "LOT"
    assert option["price"] == 500
    assert "booking_token" not in option
    assert "return_status" not in result


@pytest.mark.asyncio
async def test_search_flights_malformed_initial_response() -> None:
    client = AsyncMock()
    client.search_flights.return_value = "not-a-dict"
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-17",
        ctx=ctx,
    )

    assert result["status"] == "malformed"


@pytest.mark.asyncio
async def test_search_flights_prunes_unused_provider_fields() -> None:
    raw = {
        "best_flights": [
            {
                "flights": [
                    {
                        "departure_airport": {
                            "id": "WAW",
                            "name": "Warsaw",
                            "time": "2026-12-15 08:00",
                        },
                        "arrival_airport": {
                            "id": "LHR",
                            "name": "London",
                            "time": "2026-12-15 11:00",
                        },
                        "airline": "LOT",
                        "airline_logo": "https://logo",
                        "flight_number": "LO 123",
                        "duration": 180,
                        "extensions": ["x"],
                        "travel_class": "Economy",
                    }
                ],
                "total_duration": 180,
                "price": 500,
                "departure_token": "tok-1",
                "carbon_emissions": {"this_flight": 1},
                "booking_token": "book",
            }
        ],
        "other_flights": [],
        "search_metadata": {"id": "s"},
        "price_insights": {"lowest_price": 1},
    }
    client = AsyncMock()
    client.search_flights.return_value = raw
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW", arrival_id="LHR", outbound_date="2026-12-15", ctx=ctx
    )

    assert set(result) == {
        "best_flights",
        "other_flights",
        "return_status",
        "requested_currency",
        "confirmed_currency",
    }
    option = result["best_flights"][0]
    assert set(option) == {"flights", "total_duration", "price", "departure_token"}
    leg = option["flights"][0]
    assert set(leg) == {
        "departure_airport",
        "arrival_airport",
        "airline",
        "flight_number",
        "duration",
    }
    assert leg["departure_airport"] == {"id": "WAW", "time": "2026-12-15 08:00"}
    assert "search_metadata" not in result
    assert "carbon_emissions" not in option


@pytest.mark.asyncio
async def test_search_flights_confirms_currency_from_provider_echo() -> None:
    client = AsyncMock()
    response = _outbound(token=None)
    response["search_parameters"] = {"engine": "google_flights", "currency": "EUR"}
    client.search_flights.return_value = response
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        currency="EUR",
        ctx=ctx,
    )

    assert result["requested_currency"] == "EUR"
    assert result["confirmed_currency"] == "EUR"


@pytest.mark.asyncio
async def test_search_flights_currency_unknown_without_provider_echo() -> None:
    client = AsyncMock()
    client.search_flights.return_value = _outbound(token=None)
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        currency="EUR",
        ctx=ctx,
    )

    assert result["requested_currency"] == "EUR"
    assert result["confirmed_currency"] is None


@pytest.mark.asyncio
async def test_search_flights_currency_unknown_when_echo_differs() -> None:
    client = AsyncMock()
    response = _outbound(token=None)
    response["search_parameters"] = {"engine": "google_flights", "currency": "USD"}
    client.search_flights.return_value = response
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        currency="EUR",
        ctx=ctx,
    )

    assert result["confirmed_currency"] is None


@pytest.mark.asyncio
async def test_search_flights_omitted_currency_is_unknown() -> None:
    client = AsyncMock()
    response = _outbound(token=None)
    response["search_parameters"] = {"engine": "google_flights", "currency": "USD"}
    client.search_flights.return_value = response
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        ctx=ctx,
    )

    assert result["requested_currency"] is None
    assert result["confirmed_currency"] is None


@pytest.mark.asyncio
async def test_search_flights_unsupported_currency_is_unknown() -> None:
    client = AsyncMock()
    response = _outbound(token=None)
    response["search_parameters"] = {"engine": "google_flights", "currency": "XYZ"}
    client.search_flights.return_value = response
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        currency="XYZ",
        ctx=ctx,
    )

    assert result["confirmed_currency"] is None


@pytest.mark.asyncio
async def test_search_flights_round_trip_confirms_when_both_echo() -> None:
    client = AsyncMock()
    outbound = _outbound()
    outbound["search_parameters"] = {"engine": "google_flights", "currency": "PLN"}
    continuation = {
        "search_parameters": {"engine": "google_flights", "currency": "PLN"},
        "best_flights": [_return_option()],
        "other_flights": [],
    }
    client.search_flights.side_effect = [outbound, continuation]
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-17",
        currency="PLN",
        ctx=ctx,
    )

    assert result["return_status"] == "available"
    assert result["confirmed_currency"] == "PLN"


@pytest.mark.asyncio
async def test_search_flights_round_trip_unknown_when_continuation_echo_missing() -> (
    None
):
    client = AsyncMock()
    outbound = _outbound()
    outbound["search_parameters"] = {"engine": "google_flights", "currency": "PLN"}
    continuation = {"best_flights": [_return_option()], "other_flights": []}
    client.search_flights.side_effect = [outbound, continuation]
    ctx = _context(client)

    result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-17",
        currency="PLN",
        ctx=ctx,
    )

    assert result["return_status"] == "available"
    assert result["confirmed_currency"] is None


@pytest.mark.asyncio
async def test_search_hotels_returns_only_hotels() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {
        "properties": [
            {
                "name": "Central Hotel",
                "total_rate": "$800",
                "gps_coordinates": {"latitude": 1.0, "longitude": 2.0},
            }
        ],
        "search_metadata": {"id": "s"},
        "brands": [{"name": "x"}],
        "ads": [],
    }
    ctx = _context(client)

    result = await search_hotels(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        ctx=ctx,
    )

    assert set(result) == {"hotels"}
    assert result["hotels"][0]["name"] == "Central Hotel"


@pytest.mark.asyncio
async def test_search_hotels_preserves_verified_images() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {
        "properties": [
            {
                "name": "Central Hotel",
                "total_rate": "$800",
                "gps_coordinates": {"latitude": 1.0, "longitude": 2.0},
                "images": [
                    {"original_image": "https://img.example/full.jpg"},
                    {"thumbnail": "/relative.jpg"},
                ],
            }
        ]
    }
    ctx = _context(client)

    result = await search_hotels(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        ctx=ctx,
    )

    # Only absolute image URLs survive normalization.
    assert result["hotels"][0]["images"] == ["https://img.example/full.jpg"]


@pytest.mark.asyncio
async def test_search_hotels_forwards_currency() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {"properties": []}
    ctx = _context(client)

    await search_hotels(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        currency="EUR",
        ctx=ctx,
    )

    client.search_hotels.assert_awaited_once_with(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        currency="EUR",
    )


@pytest.mark.asyncio
async def test_search_hotels_parses_requested_currency() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {
        "properties": [
            {
                "name": "Hotel de Ville",
                "total_rate": "€800",
                "gps_coordinates": {"latitude": 1.0, "longitude": 2.0},
            }
        ]
    }
    ctx = _context(client)

    result = await search_hotels(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        currency="EUR",
        ctx=ctx,
    )

    assert result["hotels"][0]["currency"] == "EUR"


@pytest.mark.asyncio
async def test_search_hotels_ambiguous_dollar_is_not_assumed_usd() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {
        "properties": [
            {
                "name": "Hotel Dollar",
                "total_rate": "$800",
                "gps_coordinates": {"latitude": 1.0, "longitude": 2.0},
            }
        ]
    }
    ctx = _context(client)

    result = await search_hotels(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        currency="EUR",
        ctx=ctx,
    )

    assert result["hotels"][0]["currency"] is None


@pytest.mark.asyncio
async def test_search_hotels_confirmed_requested_currency() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {
        "search_parameters": {"engine": "google_hotels", "currency": "EUR"},
        "properties": [
            {
                "name": "Hotel Euro",
                "total_rate": "$800",
                "gps_coordinates": {"latitude": 1.0, "longitude": 2.0},
            }
        ],
    }
    ctx = _context(client)

    result = await search_hotels(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        currency="EUR",
        ctx=ctx,
    )

    assert result["hotels"][0]["currency"] == "EUR"


@pytest.mark.asyncio
async def test_search_hotels_unconfirmed_requested_currency() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {
        "search_parameters": {"engine": "google_hotels", "currency": "USD"},
        "properties": [
            {
                "name": "Hotel Unknown",
                "total_rate": "$800",
                "gps_coordinates": {"latitude": 1.0, "longitude": 2.0},
            }
        ],
    }
    ctx = _context(client)

    result = await search_hotels(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        currency="EUR",
        ctx=ctx,
    )

    assert result["hotels"][0]["currency"] is None


@pytest.mark.asyncio
async def test_search_hotels_explicit_currency_code_in_response() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {
        "properties": [
            {
                "name": "Hotel Pound",
                "currency": "GBP",
                "total_rate": "$800",
                "gps_coordinates": {"latitude": 1.0, "longitude": 2.0},
            }
        ]
    }
    ctx = _context(client)

    result = await search_hotels(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        currency="EUR",
        ctx=ctx,
    )

    assert result["hotels"][0]["currency"] == "GBP"


def _hotel_tool_message(payload: Any) -> ToolMessage:
    return ToolMessage(
        content=json.dumps(payload),
        tool_call_id="h1",
        name="travel-search_search_hotels",
    )


@pytest.mark.asyncio
async def test_search_hotels_missing_properties_is_malformed() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {"search_metadata": {"id": "s"}}
    ctx = _context(client)

    result = await search_hotels(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        ctx=ctx,
    )

    assert result["status"] == "malformed"
    assert "hotels" not in result
    assert extract_hotels([_hotel_tool_message(result)]).status == STATUS_FAILED


@pytest.mark.asyncio
async def test_search_hotels_non_list_properties_is_malformed() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {"properties": {"not": "a list"}}
    ctx = _context(client)

    result = await search_hotels(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        ctx=ctx,
    )

    assert result["status"] == "malformed"
    assert extract_hotels([_hotel_tool_message(result)]).status == STATUS_FAILED


@pytest.mark.asyncio
async def test_search_hotels_invalid_dates_is_malformed() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {"properties": []}
    ctx = _context(client)

    result = await search_hotels(
        q="hotels in Paris",
        check_in_date="not-a-date",
        check_out_date="also-not",
        ctx=ctx,
    )

    assert result["status"] == "malformed"
    assert "hotels" not in result


@pytest.mark.asyncio
async def test_search_hotels_empty_result_is_no_results() -> None:
    client = AsyncMock()
    client.search_hotels.return_value = {"properties": []}
    ctx = _context(client)

    result = await search_hotels(
        q="hotels in Paris",
        check_in_date="2026-12-15",
        check_out_date="2026-12-20",
        ctx=ctx,
    )

    assert result == {"hotels": []}
    assert extract_hotels([_hotel_tool_message(result)]).status == STATUS_NO_RESULTS
