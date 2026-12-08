"""Focused tests for the Transport Agent's deterministic tool-call enforcement.

Model-authored flight/hotel options must never be used when the corresponding
MCP search tool was not actually called. All provider responses are mocked.
"""

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from travel_agent.agents.transport import TransportResponse
from travel_agent.graph import nodes
from travel_agent.schemas import FlightOption, HotelOption, TravelRequest
from travel_agent.state import create_initial_state

FLIGHT_TOOL = "travel-search_search_flights"
HOTEL_TOOL = "travel-search_search_hotels"


def _request() -> TravelRequest:
    return TravelRequest(
        origin="Warsaw, Poland",
        destination="London, United Kingdom",
        departure_date=date(2026, 12, 15),
        return_date=date(2026, 12, 17),
        adults=1,
        currency="PLN",
    )


def _model_response() -> TransportResponse:
    return TransportResponse(
        flight_options=[
            FlightOption(
                airline="MODEL-AIR",
                departure_airport="XXX",
                arrival_airport="YYY",
                departure_at=datetime(2026, 12, 15, 1, 0),
                arrival_at=datetime(2026, 12, 15, 2, 0),
                duration_minutes=60,
                stops=0,
                price=Decimal("1"),
                currency="PLN",
            )
        ],
        hotel_options=[
            HotelOption(
                name="MODEL HOTEL",
                currency="PLN",
                check_in_date=date(2026, 12, 15),
                check_out_date=date(2026, 12, 17),
                price_total=Decimal("1"),
            )
        ],
        notes=["model note"],
    )


def _flight_payload(*, empty: bool = False) -> dict[str, Any]:
    options: list[Any] = []
    if not empty:
        options.append(
            {
                "flights": [
                    {
                        "departure_airport": {"id": "WAW", "time": "2026-12-15 08:00"},
                        "arrival_airport": {"id": "LHR", "time": "2026-12-15 11:00"},
                        "airline": "REAL-AIR",
                        "flight_number": "LO 1",
                        "duration": 180,
                    }
                ],
                "total_duration": 180,
                "price": 500,
            }
        )
    return {
        "best_flights": options,
        "other_flights": [],
        "return_status": "one_way",
        "requested_currency": "PLN",
    }


def _hotel_payload(*, empty: bool = False) -> dict[str, Any]:
    hotels: list[Any] = []
    if not empty:
        hotels.append(
            {
                "name": "REAL HOTEL",
                "currency": "PLN",
                "check_in_date": "2026-12-15",
                "check_out_date": "2026-12-17",
                "price_total": "800",
            }
        )
    return {"hotels": hotels}


def _messages(
    *,
    flights: dict[str, Any] | None = None,
    hotels: dict[str, Any] | None = None,
    flight_error: bool = False,
    hotel_error: bool = False,
) -> list[Any]:
    calls: list[dict[str, Any]] = []
    messages: list[Any] = []
    if flights is not None or flight_error:
        calls.append({"name": FLIGHT_TOOL, "args": {}, "id": "f1", "type": "tool_call"})
        messages.append(
            ToolMessage(
                content=(
                    "provider failed" if flight_error else json.dumps(flights or {})
                ),
                tool_call_id="f1",
                name=FLIGHT_TOOL,
                status="error" if flight_error else "success",
            )
        )
    if hotels is not None or hotel_error:
        calls.append({"name": HOTEL_TOOL, "args": {}, "id": "h1", "type": "tool_call"})
        messages.append(
            ToolMessage(
                content=(
                    "provider failed" if hotel_error else json.dumps(hotels or {})
                ),
                tool_call_id="h1",
                name=HOTEL_TOOL,
                status="error" if hotel_error else "success",
            )
        )
    if calls:
        return [AIMessage(content="", tool_calls=calls), *messages]
    return list(messages)


def _install_transport(monkeypatch: pytest.MonkeyPatch, messages: list[Any]) -> None:
    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return {"structured_response": _model_response(), "messages": messages}

    async def fake_create(currency: str | None = None) -> Any:
        return FakeAgent()

    monkeypatch.setattr(nodes, "create_transport_agent", fake_create)


@pytest.mark.asyncio
async def test_neither_search_tool_called(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(monkeypatch, messages=[])

    result = await nodes.transport_agent(create_initial_state(_request()))

    assert result["flight_options"] == []
    assert result["hotel_options"] == []
    assert any("Flight search was not performed" in note for note in result["notes"])
    assert any("Hotel search was not performed" in note for note in result["notes"])


@pytest.mark.asyncio
async def test_only_flight_search_called(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(monkeypatch, _messages(flights=_flight_payload()))

    result = await nodes.transport_agent(create_initial_state(_request()))

    assert [flight.airline for flight in result["flight_options"]] == ["REAL-AIR"]
    assert result["hotel_options"] == []
    assert any("Hotel search was not performed" in note for note in result["notes"])
    assert not any(
        "Flight search was not performed" in note for note in result["notes"]
    )


@pytest.mark.asyncio
async def test_only_hotel_search_called(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(monkeypatch, _messages(hotels=_hotel_payload()))

    result = await nodes.transport_agent(create_initial_state(_request()))

    assert result["flight_options"] == []
    assert [hotel.name for hotel in result["hotel_options"]] == ["REAL HOTEL"]
    assert any("Flight search was not performed" in note for note in result["notes"])
    assert not any("Hotel search was not performed" in note for note in result["notes"])


@pytest.mark.asyncio
async def test_both_search_tools_called(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(
        monkeypatch,
        _messages(flights=_flight_payload(), hotels=_hotel_payload()),
    )

    result = await nodes.transport_agent(create_initial_state(_request()))

    assert [flight.airline for flight in result["flight_options"]] == ["REAL-AIR"]
    assert [hotel.name for hotel in result["hotel_options"]] == ["REAL HOTEL"]
    assert not any("was not performed" in note for note in result["notes"])


@pytest.mark.asyncio
async def test_called_but_empty_results_are_not_not_called(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_transport(
        monkeypatch,
        _messages(
            flights=_flight_payload(empty=True), hotels=_hotel_payload(empty=True)
        ),
    )

    result = await nodes.transport_agent(create_initial_state(_request()))

    assert result["flight_options"] == []
    assert result["hotel_options"] == []
    assert not any("was not performed" in note for note in result["notes"])


@pytest.mark.asyncio
async def test_tool_execution_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_transport(monkeypatch, _messages(flight_error=True, hotel_error=True))

    result = await nodes.transport_agent(create_initial_state(_request()))

    assert result["flight_options"] == []
    assert result["hotel_options"] == []
    assert not any("was not performed" in note for note in result["notes"])


@pytest.mark.asyncio
async def test_model_options_ignored_when_tools_not_called(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_transport(monkeypatch, messages=[])

    result = await nodes.transport_agent(create_initial_state(_request()))

    assert all(flight.airline != "MODEL-AIR" for flight in result["flight_options"])
    assert all(hotel.name != "MODEL HOTEL" for hotel in result["hotel_options"])
    assert "model note" in result["notes"]


@pytest.mark.asyncio
async def test_successful_search_preserved_when_other_not_called(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_transport(monkeypatch, _messages(flights=_flight_payload()))

    result = await nodes.transport_agent(create_initial_state(_request()))

    assert len(result["flight_options"]) == 1
    assert result["flight_options"][0].airline == "REAL-AIR"
    assert result["hotel_options"] == []
