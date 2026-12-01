"""Tests for the shared LangGraph travel state."""

import operator
from datetime import date, datetime
from decimal import Decimal
from typing import get_type_hints, is_typeddict

from langgraph.graph import StateGraph

from travel_agent.schemas import (
    FlightOption,
    TravelPlan,
    TravelRequest,
    WeatherForecast,
)
from travel_agent.state import TravelState, create_initial_state

REDUCER_FIELDS = ["flight_options", "places", "notes", "errors"]
SCALAR_FIELDS = [
    "request",
    "hotel_options",
    "selected_flight",
    "selected_hotel",
    "weather",
    "itinerary",
    "estimated_total_cost",
    "final_plan",
    "status",
]
EXPECTED_FIELDS = {
    "request",
    "flight_options",
    "hotel_options",
    "selected_flight",
    "selected_hotel",
    "places",
    "weather",
    "itinerary",
    "estimated_total_cost",
    "notes",
    "errors",
    "final_plan",
    "status",
}


def make_request() -> TravelRequest:
    return TravelRequest(
        origin="Warsaw, Poland",
        destination="Lisbon, Portugal",
        departure_date=date(2026, 6, 1),
        return_date=date(2026, 6, 10),
        adults=2,
    )


def make_flight() -> FlightOption:
    return FlightOption(
        airline="LOT",
        departure_airport="WAW",
        arrival_airport="LIS",
        departure_at=datetime(2026, 6, 1, 8, 0),
        arrival_at=datetime(2026, 6, 1, 11, 30),
        duration_minutes=210,
        stops=0,
        price=Decimal("199.99"),
        currency="EUR",
    )


def test_state_is_typed_dict() -> None:
    assert is_typeddict(TravelState)


def test_state_has_expected_fields() -> None:
    assert set(TravelState.__annotations__) == EXPECTED_FIELDS


def test_initial_state_with_valid_request() -> None:
    request = make_request()
    state = create_initial_state(request)

    assert state["request"] is request
    assert state["status"] == "pending"


def test_default_values_for_optional_fields() -> None:
    state = create_initial_state(make_request())

    assert state["flight_options"] == []
    assert state["hotel_options"] == []
    assert state["selected_flight"] is None
    assert state["selected_hotel"] is None
    assert state["places"] == []
    assert state["weather"] is None
    assert state["itinerary"] == []
    assert state["estimated_total_cost"] is None
    assert state["notes"] == []
    assert state["errors"] == []
    assert state["final_plan"] is None


def test_list_fields_use_operator_add_reducer() -> None:
    hints = get_type_hints(TravelState, include_extras=True)

    for field in REDUCER_FIELDS:
        assert hints[field].__metadata__ == (operator.add,)


def test_scalar_fields_do_not_use_a_reducer() -> None:
    hints = get_type_hints(TravelState, include_extras=True)

    for field in SCALAR_FIELDS:
        assert not hasattr(hints[field], "__metadata__")


def test_list_reducer_accumulates_values() -> None:
    hints = get_type_hints(TravelState, include_extras=True)
    reducer = hints["flight_options"].__metadata__[0]

    flight = make_flight()
    assert reducer([], [flight]) == [flight]
    assert reducer([flight], [flight]) == [flight, flight]


def test_notes_and_errors_reducers_accumulate() -> None:
    hints = get_type_hints(TravelState, include_extras=True)

    assert hints["notes"].__metadata__[0](["a"], ["b"]) == ["a", "b"]
    assert hints["errors"].__metadata__[0]([], ["boom"]) == ["boom"]


def test_updating_scalar_fields() -> None:
    state = create_initial_state(make_request())

    weather = WeatherForecast(
        latitude=38.7223,
        longitude=-9.1393,
        timezone="Europe/Lisbon",
        forecast_available=True,
    )
    state["status"] = "completed"
    state["weather"] = weather

    assert state["status"] == "completed"
    assert state["weather"] is weather


def test_state_accepts_travel_plan() -> None:
    state = create_initial_state(make_request())
    plan = TravelPlan(request=state["request"], currency="EUR")

    state["final_plan"] = plan

    assert state["final_plan"] is plan


def test_state_is_compatible_with_langgraph() -> None:
    graph = StateGraph(TravelState)

    assert graph is not None
