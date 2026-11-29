"""Tests for the Travel Planner LangGraph workflow."""

from datetime import date
from typing import Any

from travel_agent.graph import graph
from travel_agent.graph.builder import build_graph
from travel_agent.schemas import TravelRequest
from travel_agent.state import create_initial_state


def make_request() -> TravelRequest:
    return TravelRequest(
        origin="Warsaw, Poland",
        destination="Lisbon, Portugal",
        departure_date=date(2026, 6, 1),
        return_date=date(2026, 6, 10),
        adults=2,
    )


def invoke_state() -> dict[str, Any]:
    return graph.invoke(create_initial_state(make_request()))


def test_graph_compiles() -> None:
    compiled = build_graph().compile()

    assert compiled is not None


def test_invoke_with_valid_initial_state() -> None:
    result = invoke_state()

    assert result["request"].origin == "Warsaw, Poland"
    assert result["request"].destination == "Lisbon, Portugal"


def test_both_parallel_agents_execute() -> None:
    notes = invoke_state()["notes"]

    assert any("Transport agent" in note for note in notes)
    assert any("Destination agent" in note for note in notes)


def test_final_status_is_completed() -> None:
    assert invoke_state()["status"] == "completed"


def test_notes_from_all_nodes_are_preserved() -> None:
    notes = invoke_state()["notes"]

    assert len(notes) == 4
    assert any("Transport agent" in note for note in notes)
    assert any("Destination agent" in note for note in notes)
    assert "Itinerary agent" in notes[-2]
    assert "Notify user" in notes[-1]


def test_execution_order() -> None:
    order = [
        node
        for chunk in graph.stream(
            create_initial_state(make_request()), stream_mode="updates"
        )
        for node in chunk
    ]

    assert order[0] == "initialize"
    assert set(order[1:3]) == {"transport_agent", "destination_agent"}
    assert order[3] == "itinerary_agent"
    assert order[4] == "notify_user"
    assert len(order) == 5
