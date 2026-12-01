"""Integration test for the round-trip flight flow (all provider calls mocked).

Wires the real Travel Search MCP tool (with a mocked SerpApi client) into the
deterministic flight parser, itinerary validation, final TravelPlan assembly and
Telegram formatting, to cover the round-trip flow end to end without the full
workflow or any live API calls.
"""

import json
from datetime import date, datetime
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from mcp.server.mcpserver import Context

from travel_agent.flights import extract_flights
from travel_agent.graph import nodes
from travel_agent.itinerary import validate_itinerary
from travel_agent.mcp_servers.travel_search.server import search_flights
from travel_agent.schemas import ItineraryActivity, ItineraryDay, TravelRequest
from travel_agent.state import create_initial_state

FLIGHT_TOOL = "travel-search_search_flights"


class _FakeRequestContext:
    def __init__(self, client: Any) -> None:
        self.lifespan_context = client


class _FakeContext:
    def __init__(self, client: Any) -> None:
        self.request_context = _FakeRequestContext(client)


def _context(client: Any) -> Context[Any]:
    return cast("Context[Any]", _FakeContext(client))


def _request() -> TravelRequest:
    return TravelRequest(
        origin="Warsaw, Poland",
        destination="London, United Kingdom",
        departure_date=date(2026, 12, 15),
        return_date=date(2026, 12, 17),
        adults=1,
        currency="EUR",
    )


def _leg(
    flight_number: str,
    dep: str,
    arr: str,
    dep_time: str,
    arr_time: str,
) -> dict[str, Any]:
    return {
        "departure_airport": {"id": dep, "time": dep_time},
        "arrival_airport": {"id": arr, "time": arr_time},
        "airline": "LOT",
        "flight_number": flight_number,
        "duration": 180,
    }


def _outbound_option(
    *, flight_number: str, dep_time: str, token: str | None
) -> dict[str, Any]:
    option: dict[str, Any] = {
        "flights": [_leg(flight_number, "WAW", "LHR", dep_time, "2026-12-15 11:00")],
        "total_duration": 180,
        "price": 500,
    }
    if token is not None:
        option["departure_token"] = token
    return option


def _return_option() -> dict[str, Any]:
    return {
        "flights": [_leg("LO 9", "LHR", "WAW", "2026-12-17 18:00", "2026-12-17 21:00")],
        "total_duration": 180,
        "price": 500,
    }


def _messages(tool_result: Any) -> list[Any]:
    return [
        AIMessage(
            content="",
            tool_calls=[
                {"name": FLIGHT_TOOL, "args": {}, "id": "f1", "type": "tool_call"}
            ],
        ),
        ToolMessage(
            content=[{"type": "text", "text": json.dumps(tool_result)}],
            tool_call_id="f1",
            name=FLIGHT_TOOL,
        ),
    ]


def _state_with_flights(flights: list[Any]) -> dict[str, Any]:
    state = create_initial_state(_request())
    state["flight_options"] = flights
    return state


@pytest.mark.asyncio
async def test_round_trip_flows_from_mcp_response_to_telegram() -> None:
    # The mocked SerpApi client returns two outbound options, then the return
    # options for the first option's departure_token (the MCP tool's behaviour).
    client = AsyncMock()
    client.search_flights.side_effect = [
        {
            "best_flights": [
                _outbound_option(
                    flight_number="LO 1", dep_time="2026-12-15 08:00", token="tok-1"
                ),
                _outbound_option(
                    flight_number="LO 2", dep_time="2026-12-15 12:00", token="tok-2"
                ),
            ],
            "other_flights": [],
        },
        {"best_flights": [_return_option()], "other_flights": []},
    ]
    ctx = _context(client)

    tool_result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-17",
        currency="EUR",
        ctx=ctx,
    )

    assert tool_result["return_status"] == "available"
    assert client.search_flights.await_count == 2

    extraction = extract_flights(_messages(tool_result), "EUR")

    assert extraction.status == "available"
    assert len(extraction.flights) == 2
    selected, alternative = extraction.flights
    assert selected.has_return is True
    assert selected.return_departure_at == datetime(2026, 12, 17, 18, 0)
    assert selected.return_arrival_at == datetime(2026, 12, 17, 21, 0)
    assert selected.return_flight_number == "LO 9"
    # Only the continued outbound option received the return leg.
    assert alternative.has_return is False

    # Itinerary constraint uses the return departure (18:00), not the outbound
    # departure (08:00): 18:00 - 180 min = 15:00.
    late = [
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[
                ItineraryActivity(
                    name="Late",
                    category="tourism.attraction",
                    time="14:00",
                    end_time="15:30",
                )
            ],
        )
    ]
    _, _, late_issues = validate_itinerary(late, _request(), extraction.flights)
    assert any("departure buffer" in issue for issue in late_issues)

    on_time = [
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[
                ItineraryActivity(
                    name="Ok",
                    category="tourism.attraction",
                    time="13:00",
                    end_time="15:00",
                )
            ],
        )
    ]
    _, _, on_time_issues = validate_itinerary(on_time, _request(), extraction.flights)
    assert on_time_issues == []

    plan = nodes.build_travel_plan(_state_with_flights(extraction.flights))

    assert plan.flight_options[0].return_departure_at == datetime(2026, 12, 17, 18, 0)
    assert plan.flight_options[1].has_return is False

    text = nodes._format_plan(plan)
    expected_outbound = (
        "Outbound: LOT LO 1 WAW -> LHR 2026-12-15 08:00 -> "
        "2026-12-15 11:00 (500 EUR, direct)"
    )
    assert expected_outbound in text
    assert "Return: LOT LO 9 LHR -> WAW 2026-12-17 18:00 -> 2026-12-17 21:00" in text


@pytest.mark.asyncio
async def test_round_trip_without_return_details_is_conservative() -> None:
    client = AsyncMock()
    client.search_flights.return_value = {
        "best_flights": [
            _outbound_option(
                flight_number="LO 1", dep_time="2026-12-15 08:00", token=None
            )
        ],
        "other_flights": [],
    }
    ctx = _context(client)

    tool_result = await search_flights(
        departure_id="WAW",
        arrival_id="LHR",
        outbound_date="2026-12-15",
        return_date="2026-12-17",
        currency="EUR",
        ctx=ctx,
    )

    assert tool_result["return_status"] == "missing_token"
    assert client.search_flights.await_count == 1

    extraction = extract_flights(_messages(tool_result), "EUR")
    assert extraction.flights[0].has_return is False

    days = [
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[
                ItineraryActivity(
                    name="Any",
                    category="tourism.attraction",
                    time="12:00",
                    end_time="13:00",
                )
            ],
        )
    ]
    _, _, issues = validate_itinerary(days, _request(), extraction.flights)
    assert any("kept free" in issue for issue in issues)

    text = nodes._format_plan(
        nodes.build_travel_plan(_state_with_flights(extraction.flights))
    )

    assert "Return flight details are unavailable." in text
    assert "  Return:" not in text
