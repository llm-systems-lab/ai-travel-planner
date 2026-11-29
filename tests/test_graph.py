"""Tests for the Travel Planner orchestration graph (all agents mocked)."""

import asyncio
from datetime import date, datetime
from decimal import Decimal
from typing import Any, cast

import pytest

from travel_agent.agents.destination import DestinationResponse
from travel_agent.agents.itinerary import ItineraryResponse
from travel_agent.agents.transport import TransportResponse
from travel_agent.graph import graph, nodes
from travel_agent.schemas import (
    FlightOption,
    HotelOption,
    ItineraryActivity,
    ItineraryDay,
    Place,
    TravelRequest,
    WeatherForecast,
)
from travel_agent.state import TravelState, create_initial_state


def make_request() -> TravelRequest:
    return TravelRequest(
        origin="Warsaw, Poland",
        destination="London, United Kingdom",
        departure_date=date(2026, 12, 15),
        return_date=date(2026, 12, 17),
        adults=1,
        currency="PLN",
    )


def transport_response() -> TransportResponse:
    return TransportResponse(
        flight_options=[
            FlightOption(
                airline="LOT",
                departure_airport="WAW",
                arrival_airport="LHR",
                departure_at=datetime(2026, 12, 15, 8, 0),
                arrival_at=datetime(2026, 12, 15, 11, 0),
                duration_minutes=180,
                stops=0,
                price=Decimal("500"),
                currency="PLN",
            )
        ],
        hotel_options=[
            HotelOption(
                name="Central Hotel",
                currency="PLN",
                check_in_date=date(2026, 12, 15),
                check_out_date=date(2026, 12, 17),
                price_total=Decimal("800"),
            )
        ],
        notes=["transport note"],
    )


def destination_response() -> DestinationResponse:
    return DestinationResponse(
        places=[
            Place(
                name="Tower of London",
                category="tourism.attraction",
                latitude=51.5081,
                longitude=-0.0759,
            )
        ],
        weather=WeatherForecast(
            latitude=51.5074,
            longitude=-0.1278,
            timezone="Europe/London",
            forecast_available=True,
        ),
        notes=["destination note"],
    )


def itinerary_response() -> ItineraryResponse:
    return ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 15),
                title="Arrival",
                activities=[
                    ItineraryActivity(
                        time="14:00",
                        name="Tower of London",
                        category="tourism.attraction",
                    )
                ],
            )
        ],
        notes=["itinerary note"],
    )


class FakeAgent:
    def __init__(self, response: Any) -> None:
        self._response = response

    async def ainvoke(self, _input: Any) -> dict[str, Any]:
        return {"structured_response": self._response}


def install_agents(
    monkeypatch: pytest.MonkeyPatch,
    *,
    transport: Any = "ok",
    destination: Any = "ok",
    itinerary: Any = "ok",
    notification_error: Exception | None = None,
    calls: list[str] | None = None,
    on_transport: Any = None,
    on_destination: Any = None,
) -> list[str]:
    """Patch the agent factories and notification with recording mocks."""
    recorded = calls if calls is not None else []

    def factory(name: str, outcome: Any, response: Any, hook: Any):
        async def _factory() -> Any:
            recorded.append(name)
            if hook is not None:
                await hook()
            if isinstance(outcome, Exception):
                raise outcome
            return FakeAgent(response)

        return _factory

    monkeypatch.setattr(
        nodes,
        "create_transport_agent",
        factory("transport", transport, transport_response(), on_transport),
    )
    monkeypatch.setattr(
        nodes,
        "create_destination_agent",
        factory("destination", destination, destination_response(), on_destination),
    )
    monkeypatch.setattr(
        nodes,
        "create_itinerary_agent",
        factory("itinerary", itinerary, itinerary_response(), None),
    )

    async def fake_notification(_text: str) -> None:
        recorded.append("notify")
        if notification_error is not None:
            raise notification_error

    monkeypatch.setattr(nodes, "send_plan_notification", fake_notification)
    return recorded


async def invoke() -> dict[str, Any]:
    return await graph.ainvoke(create_initial_state(make_request()))


def test_graph_compiles() -> None:
    from travel_agent.graph.builder import build_graph

    assert build_graph().compile() is not None


@pytest.mark.asyncio
async def test_successful_complete_workflow(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = install_agents(monkeypatch)

    result = await invoke()

    assert result["status"] == "completed"
    assert result["errors"] == []
    assert result["final_plan"] is not None
    assert set(calls) == {"transport", "destination", "itinerary", "notify"}


@pytest.mark.asyncio
async def test_final_plan_assembly(monkeypatch: pytest.MonkeyPatch) -> None:
    install_agents(monkeypatch)

    result = await invoke()
    plan = result["final_plan"]

    assert plan is not None
    assert plan.request.origin == "Warsaw, Poland"
    assert [f.airline for f in plan.flight_options] == ["LOT"]
    assert [h.name for h in plan.hotel_options] == ["Central Hotel"]
    assert [p.name for p in plan.places] == ["Tower of London"]
    assert plan.weather is not None
    assert [day.title for day in plan.itinerary] == ["Arrival"]
    assert plan.currency == "PLN"
    assert plan.estimated_total_cost == Decimal("1300")
    assert "transport note" in plan.notes
    assert "destination note" in plan.notes
    assert "itinerary note" in plan.notes


@pytest.mark.asyncio
async def test_transport_failure_keeps_destination_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_agents(monkeypatch, transport=RuntimeError("transport down"))

    result = await invoke()

    assert result["status"] == "completed"
    assert any("Transport Agent failed" in error for error in result["errors"])
    assert result["flight_options"] == []
    assert [p.name for p in result["places"]] == ["Tower of London"]
    assert result["final_plan"] is not None
    assert result["final_plan"].flight_options == []


@pytest.mark.asyncio
async def test_destination_failure_keeps_transport_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_agents(monkeypatch, destination=RuntimeError("destination down"))

    result = await invoke()

    assert result["status"] == "completed"
    assert any("Destination Agent failed" in error for error in result["errors"])
    assert result["places"] == []
    assert [f.airline for f in result["flight_options"]] == ["LOT"]
    assert result["final_plan"] is not None


@pytest.mark.asyncio
async def test_both_research_agents_failing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = install_agents(
        monkeypatch,
        transport=RuntimeError("transport down"),
        destination=RuntimeError("destination down"),
    )

    result = await invoke()

    assert result["status"] == "failed"
    assert result["final_plan"] is None
    assert len(result["errors"]) >= 2
    assert "itinerary" not in calls
    assert "notify" not in calls


@pytest.mark.asyncio
async def test_itinerary_failure_still_assembles_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_agents(monkeypatch, itinerary=RuntimeError("itinerary down"))

    result = await invoke()

    assert result["status"] == "completed"
    assert any("Itinerary Agent failed" in error for error in result["errors"])
    assert result["itinerary"] == []
    assert result["final_plan"] is not None
    assert result["final_plan"].itinerary == []


@pytest.mark.asyncio
async def test_notification_failure_is_separate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_agents(monkeypatch, notification_error=RuntimeError("telegram down"))

    result = await invoke()

    assert result["status"] == "completed"
    assert result["final_plan"] is not None
    assert any("Telegram notification failed" in error for error in result["errors"])


@pytest.mark.asyncio
async def test_research_agents_run_in_parallel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: set[str] = set()
    both_started = asyncio.Event()

    async def hook(name: str) -> None:
        started.add(name)
        if len(started) == 2:
            both_started.set()
        await both_started.wait()

    install_agents(
        monkeypatch,
        on_transport=lambda: hook("transport"),
        on_destination=lambda: hook("destination"),
    )

    result = await invoke()

    assert started == {"transport", "destination"}
    assert result["status"] == "completed"


@pytest.mark.asyncio
async def test_transport_node_is_idempotent_on_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_agents(monkeypatch)
    state = create_initial_state(make_request())

    first = await nodes.transport_agent(state)
    merged = cast("TravelState", {**state, **first})
    second = await nodes.transport_agent(merged)

    assert second == {}
    assert len(first["flight_options"]) == 1
