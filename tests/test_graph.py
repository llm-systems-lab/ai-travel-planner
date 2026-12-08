"""Tests for the Travel Planner orchestration graph (all agents mocked)."""

import asyncio
import json
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from travel_agent.agents.destination import DestinationResponse
from travel_agent.agents.itinerary import ItineraryResponse
from travel_agent.agents.transport import TransportResponse
from travel_agent.graph import graph, nodes
from travel_agent.hotels import MAX_HOTELS
from travel_agent.schemas import (
    FlightOption,
    HotelOption,
    ItineraryActivity,
    ItineraryDay,
    Place,
    TravelPlan,
    TravelRequest,
    WeatherForecast,
)
from travel_agent.state import TravelState, create_initial_state
from travel_agent.tracing import run_config


def make_request() -> TravelRequest:
    return TravelRequest(
        origin="Warsaw, Poland",
        destination="London, United Kingdom",
        departure_date=date(2026, 12, 15),
        return_date=date(2026, 12, 17),
        adults=1,
        currency="PLN",
        telegram_chat_id="123456789",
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
                        end_time="16:00",
                        name="Tower of London",
                        category="tourism.attraction",
                    )
                ],
            )
        ],
        notes=["itinerary note"],
    )


class RateLimitError(Exception):
    """A stand-in for a provider 429 RESOURCE_EXHAUSTED error."""

    def __init__(self) -> None:
        super().__init__("429 RESOURCE_EXHAUSTED. Please retry in 0s.")
        self.code = 429


class FakeAgent:
    def __init__(
        self,
        response: Any,
        *,
        invoke_error: Exception | None = None,
        messages: list[Any] | None = None,
    ) -> None:
        self._response = response
        self._invoke_error = invoke_error
        self._messages = messages

    async def ainvoke(self, _input: Any) -> dict[str, Any]:
        if self._invoke_error is not None:
            raise self._invoke_error
        result: dict[str, Any] = {"structured_response": self._response}
        if self._messages is not None:
            result["messages"] = self._messages
        return result


def _local_midnight_epoch(day: date, timezone: str) -> int:
    return int(
        datetime(day.year, day.month, day.day, tzinfo=ZoneInfo(timezone)).timestamp()
    )


def weather_tool_messages() -> list[Any]:
    """A weather tool call/result covering the whole 2026-12-15..17 trip."""
    timezone = "Europe/London"
    payload = {
        "latitude": 51.5074,
        "longitude": -0.1278,
        "timezone": timezone,
        "daily": [
            {
                "time": _local_midnight_epoch(date(2026, 12, 15), timezone),
                "iconExtended": "A004D",
                "temperatureHigh": 9.0,
                "temperatureLow": 3.0,
                "precipProbability": 0.2,
                "precipIntensity": 0.0,
                "windSpeed": 4.2,
            },
            {
                "time": _local_midnight_epoch(date(2026, 12, 16), timezone),
                "iconExtended": "B002D",
                "temperatureHigh": 8.5,
                "temperatureLow": 2.5,
                "precipProbability": 0.3,
                "precipIntensity": 0.4,
                "windSpeed": 3.3,
            },
            {
                "time": _local_midnight_epoch(date(2026, 12, 17), timezone),
                "iconExtended": "C001D",
                "temperatureHigh": 7.0,
                "temperatureLow": 1.5,
                "precipProbability": 0.1,
                "precipIntensity": 0.0,
                "windSpeed": 5.0,
            },
        ],
    }
    return [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "get_weather_forecast",
                    "args": {"latitude": 51.5074, "longitude": -0.1278},
                    "id": "w1",
                    "type": "tool_call",
                }
            ],
        ),
        ToolMessage(
            content=[{"type": "text", "text": json.dumps(payload)}],
            tool_call_id="w1",
            name="get_weather_forecast",
        ),
    ]


def transport_tool_messages() -> list[Any]:
    """Flight + hotel tool results used by the shared transport fake."""
    flight_payload = {
        "best_flights": [
            {
                "flights": [
                    {
                        "departure_airport": {"id": "WAW", "time": "2026-12-15 08:00"},
                        "arrival_airport": {"id": "LHR", "time": "2026-12-15 11:00"},
                        "airline": "LOT",
                        "flight_number": "LO 1",
                        "duration": 180,
                    }
                ],
                "total_duration": 180,
                "price": 500,
            }
        ],
        "other_flights": [],
        "return_status": "one_way",
        "requested_currency": "PLN",
        "confirmed_currency": "PLN",
    }
    hotel_payload = {
        "hotels": [
            {
                "name": "Central Hotel",
                "currency": "PLN",
                "check_in_date": "2026-12-15",
                "check_out_date": "2026-12-17",
                "price_total": "800",
            }
        ]
    }
    return [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "travel-search_search_flights",
                    "args": {},
                    "id": "f1",
                    "type": "tool_call",
                },
                {
                    "name": "travel-search_search_hotels",
                    "args": {},
                    "id": "h1",
                    "type": "tool_call",
                },
            ],
        ),
        ToolMessage(
            content=[{"type": "text", "text": json.dumps(flight_payload)}],
            tool_call_id="f1",
            name="travel-search_search_flights",
        ),
        ToolMessage(
            content=[{"type": "text", "text": json.dumps(hotel_payload)}],
            tool_call_id="h1",
            name="travel-search_search_hotels",
        ),
    ]


def install_agents(
    monkeypatch: pytest.MonkeyPatch,
    *,
    transport: Any = "ok",
    destination: Any = "ok",
    itinerary: Any = "ok",
    itinerary_invoke_error: Exception | None = None,
    notification_error: Exception | None = None,
    calls: list[str] | None = None,
    on_transport: Any = None,
    on_destination: Any = None,
) -> list[str]:
    """Patch the agent factories and notification with recording mocks."""
    recorded = calls if calls is not None else []

    def factory(
        name: str,
        outcome: Any,
        response: Any,
        hook: Any,
        invoke_error: Any,
        messages: list[Any] | None = None,
    ):
        async def _factory(currency: str | None = None) -> Any:
            recorded.append(name)
            if hook is not None:
                await hook()
            if isinstance(outcome, Exception):
                raise outcome
            agent = FakeAgent(response, invoke_error=invoke_error, messages=messages)
            if name in ("transport", "destination"):
                # These factories return (agent, adapters) for deterministic
                # MCP cleanup by the node.
                return agent, []
            return agent

        return _factory

    monkeypatch.setattr(
        nodes,
        "create_transport_agent",
        factory(
            "transport",
            transport,
            transport_response(),
            on_transport,
            None,
            messages=transport_tool_messages(),
        ),
    )
    monkeypatch.setattr(
        nodes,
        "create_destination_agent",
        factory(
            "destination",
            destination,
            destination_response(),
            on_destination,
            None,
            messages=weather_tool_messages(),
        ),
    )
    monkeypatch.setattr(
        nodes,
        "create_itinerary_agent",
        factory(
            "itinerary",
            itinerary,
            itinerary_response(),
            None,
            itinerary_invoke_error,
        ),
    )

    async def fake_notification(_text: str, _chat_id: str) -> None:
        recorded.append("notify")
        if notification_error is not None:
            raise notification_error

    monkeypatch.setattr(nodes, "send_plan_notification", fake_notification)
    return recorded


async def invoke() -> dict[str, Any]:
    return await graph.ainvoke(create_initial_state(make_request()), run_config())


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
    assert [day.title for day in plan.itinerary][0] == "Arrival"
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
async def test_notification_uses_request_chat_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_agents(monkeypatch)
    sent_chat_ids: list[str] = []

    async def capture(_text: str, chat_id: str) -> None:
        sent_chat_ids.append(chat_id)

    monkeypatch.setattr(nodes, "send_plan_notification", capture)

    result = await invoke()

    assert sent_chat_ids == ["123456789"]
    assert result["status"] == "completed"


@pytest.mark.asyncio
async def test_invalid_chat_id_skips_notification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_agents(monkeypatch)
    sent_chat_ids: list[str] = []

    async def capture(_text: str, chat_id: str) -> None:
        sent_chat_ids.append(chat_id)

    monkeypatch.setattr(nodes, "send_plan_notification", capture)

    # By-pass the request-level validator to exercise the notification guard.
    request = make_request().model_copy(update={"telegram_chat_id": "not a chat"})
    state = create_initial_state(request)
    state["final_plan"] = TravelPlan(request=request, currency="PLN")

    result = await nodes.notify_user(state)

    assert sent_chat_ids == []
    assert result["status"] == "completed"
    assert any("invalid" in error for error in result["errors"])
    assert any("not valid" in note for note in result["notes"])


@pytest.mark.asyncio
async def test_notification_skipped_without_chat_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_agents(monkeypatch)
    sent_chat_ids: list[str] = []

    async def capture(_text: str, chat_id: str) -> None:
        sent_chat_ids.append(chat_id)

    monkeypatch.setattr(nodes, "send_plan_notification", capture)
    request = make_request().model_copy(update={"telegram_chat_id": None})

    result = await graph.ainvoke(create_initial_state(request), run_config())

    assert sent_chat_ids == []
    assert result["final_plan"] is not None
    assert result["status"] != "failed"


@pytest.mark.asyncio
async def test_global_chat_id_is_not_used_as_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "global-owner-chat")
    install_agents(monkeypatch)
    sent_chat_ids: list[str] = []

    async def capture(_text: str, chat_id: str) -> None:
        sent_chat_ids.append(chat_id)

    monkeypatch.setattr(nodes, "send_plan_notification", capture)

    await invoke()

    assert sent_chat_ids == ["123456789"]
    assert "global-owner-chat" not in sent_chat_ids


@pytest.mark.asyncio
async def test_notification_is_sent_exactly_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_agents(monkeypatch)
    sent_chat_ids: list[str] = []

    async def capture(_text: str, chat_id: str) -> None:
        sent_chat_ids.append(chat_id)

    monkeypatch.setattr(nodes, "send_plan_notification", capture)

    await invoke()

    assert len(sent_chat_ids) == 1


@pytest.mark.asyncio
async def test_missing_bot_token_does_not_fail_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from travel_agent.integrations.telegram import TelegramError

    install_agents(
        monkeypatch,
        notification_error=TelegramError(
            "TELEGRAM_BOT_TOKEN is not configured. Set it in the environment or `.env`."
        ),
    )

    result = await invoke()

    assert result["status"] == "completed"
    assert result["final_plan"] is not None
    assert any("Telegram notification failed" in error for error in result["errors"])
    assert any(
        "could not be delivered via Telegram" in note for note in result["notes"]
    )


def test_route_after_finalize_requires_chat_id() -> None:
    from langgraph.graph import END

    from travel_agent.graph.builder import _route_after_finalize

    request = make_request()
    state = create_initial_state(request)
    state["final_plan"] = TravelPlan(request=request, currency="PLN")
    assert _route_after_finalize(state) == "notify_user"

    state_without_chat = create_initial_state(
        request.model_copy(update={"telegram_chat_id": None})
    )
    state_without_chat["final_plan"] = TravelPlan(request=request, currency="PLN")
    assert _route_after_finalize(state_without_chat) == END

    assert _route_after_finalize(create_initial_state(request)) == END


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


def test_itinerary_prompt_includes_flight_times() -> None:
    state = create_initial_state(make_request())
    state["flight_options"] = transport_response().flight_options

    prompt = nodes._itinerary_prompt(state)

    assert "2026-12-15T08:00:00" in prompt
    assert "2026-12-15T11:00:00" in prompt
    assert "500" not in prompt


def test_itinerary_prompt_includes_trip_information() -> None:
    prompt = nodes._itinerary_prompt(create_initial_state(make_request()))

    assert "London, United Kingdom" in prompt
    assert "2026-12-15" in prompt
    assert "2026-12-17" in prompt
    assert "moderate" in prompt
    assert "PLN" in prompt


def test_itinerary_prompt_includes_only_selected_fields() -> None:
    state = create_initial_state(make_request())
    state["hotel_options"] = [
        HotelOption(
            name="Central Hotel",
            address="secret address",
            currency="PLN",
            check_in_date=date(2026, 12, 15),
            check_out_date=date(2026, 12, 17),
            booking_url="https://secret.example",
            latitude=51.5,
            longitude=-0.1,
        )
    ]
    state["places"] = [
        Place(
            name="Tower of London",
            category="tourism.attraction",
            description="Historic castle",
            latitude=51.5081,
            longitude=-0.0759,
            rating=4.7,
            website="https://secret.example",
        )
    ]

    prompt = nodes._itinerary_prompt(state)

    assert "Central Hotel" in prompt
    assert "51.5" in prompt
    assert "secret address" not in prompt
    assert "https://secret.example" not in prompt
    assert "Tower of London" in prompt
    assert "Historic castle" in prompt
    assert "4.7" in prompt


def test_itinerary_prompt_limits_places() -> None:
    state = create_initial_state(make_request())
    state["places"] = [
        Place(
            name=f"Place {index}",
            category=f"category.{index % 4}",
            latitude=51.5,
            longitude=-0.1,
        )
        for index in range(40)
    ]

    prompt = nodes._itinerary_prompt(state)

    # The limit scales with trip length rather than a fixed small constant, so a
    # longer trip keeps more of its researched places.
    expected = nodes._place_prompt_limit(state["request"])
    assert prompt.count('"name": "Place ') == expected
    assert expected > 15


@pytest.mark.asyncio
async def test_itinerary_retries_rate_limit_error() -> None:
    attempts = {"count": 0}

    class FlakyAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RateLimitError()
            return {"structured_response": itinerary_response()}

    result = await nodes._invoke_itinerary_agent(FlakyAgent(), "prompt")

    assert attempts["count"] == 2
    assert result["structured_response"] is not None


@pytest.mark.asyncio
async def test_itinerary_does_not_retry_other_errors() -> None:
    attempts = {"count": 0}

    class FailingAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            attempts["count"] += 1
            raise ValueError("bad request")

    with pytest.raises(ValueError, match="bad request"):
        await nodes._invoke_itinerary_agent(FailingAgent(), "prompt")

    assert attempts["count"] == 1


@pytest.mark.asyncio
async def test_itinerary_exhausts_retries_and_raises() -> None:
    attempts = {"count": 0}

    class AlwaysRateLimited:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            attempts["count"] += 1
            raise RateLimitError()

    with pytest.raises(RateLimitError):
        await nodes._invoke_itinerary_agent(AlwaysRateLimited(), "prompt")

    assert attempts["count"] == nodes.MAX_ITINERARY_ATTEMPTS


@pytest.mark.asyncio
async def test_graph_handles_exhausted_itinerary_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_agents(monkeypatch, itinerary_invoke_error=RateLimitError())

    result = await invoke()

    assert result["status"] == "completed"
    assert result["final_plan"] is not None
    assert any("Itinerary Agent failed" in error for error in result["errors"])


def test_format_plan_renders_hotel_links_and_escapes() -> None:
    plan = TravelPlan(
        request=make_request(),
        hotel_options=[
            HotelOption(
                name="Central <Hotel>",
                currency="PLN",
                check_in_date=date(2026, 12, 15),
                check_out_date=date(2026, 12, 17),
                price_total=Decimal("800"),
                website_url="https://example.com/h?a=1&b=2",
            ),
            HotelOption(
                name="No Link",
                currency="PLN",
                check_in_date=date(2026, 12, 15),
                check_out_date=date(2026, 12, 17),
                price_total=Decimal("900"),
            ),
        ],
        currency="PLN",
    )

    text = nodes._format_plan(plan)

    assert (
        '<a href="https://example.com/h?a=1&amp;b=2">Central &lt;Hotel&gt;</a>' in text
    )
    assert "- No Link (900 PLN)" in text


def test_format_plan_falls_back_to_booking_url() -> None:
    plan = TravelPlan(
        request=make_request(),
        hotel_options=[
            HotelOption(
                name="Bookable",
                currency="PLN",
                check_in_date=date(2026, 12, 15),
                check_out_date=date(2026, 12, 17),
                price_total=Decimal("700"),
                booking_url="https://booking.example/hotel",
            ),
        ],
        currency="PLN",
    )

    text = nodes._format_plan(plan)

    assert '<a href="https://booking.example/hotel">Bookable</a>' in text


def test_graph_has_rank_hotels_between_research_and_itinerary() -> None:
    edges = {(edge.source, edge.target) for edge in graph.get_graph().edges}

    assert ("transport_agent", "rank_hotels") in edges
    assert ("destination_agent", "rank_hotels") in edges
    assert ("rank_hotels", "itinerary_agent") in edges


@pytest.mark.asyncio
async def test_rank_hotels_node_preserves_all_hotels() -> None:
    state = create_initial_state(make_request())
    state["hotel_options"] = [
        HotelOption(
            name=f"Hotel {index}",
            currency="PLN",
            check_in_date=date(2026, 12, 15),
            check_out_date=date(2026, 12, 17),
            price_per_night=Decimal(100 + index),
            rating=4.0,
        )
        for index in range(MAX_HOTELS + 3)
    ]

    result = await nodes.rank_hotels(state)

    assert len(result["hotel_options"]) == MAX_HOTELS + 3


@pytest.mark.asyncio
async def test_rank_hotels_node_without_hotels_returns_empty_update() -> None:
    assert await nodes.rank_hotels(create_initial_state(make_request())) == {}


class FakeMCPClient:
    instances: list["FakeMCPClient"] = []

    def __init__(self, params: Any) -> None:
        self.entered = False
        self.exited = False
        FakeMCPClient.instances.append(self)

    async def __aenter__(self) -> "FakeMCPClient":
        self.entered = True
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        self.exited = True


def _two_activity_day(day: int = 16) -> ItineraryDay:
    return ItineraryDay(
        date=date(2026, 12, day),
        title="Day",
        activities=[
            ItineraryActivity(
                name="A",
                category="c",
                latitude=51.5,
                longitude=-0.1,
                coordinates_verified=True,
            ),
            ItineraryActivity(
                name="B",
                category="c",
                latitude=51.6,
                longitude=-0.2,
                coordinates_verified=True,
            ),
        ],
    )


@pytest.mark.asyncio
async def test_apply_routes_uses_distance_matrix_per_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeMCPClient.instances = []
    requests: list[list[tuple[float, float]]] = []

    async def fake_fetch(
        client: Any, coordinates: list[tuple[float, float]]
    ) -> tuple[list[list[float]], list[list[float]]]:
        requests.append(list(coordinates))
        size = len(coordinates)
        distances = [
            [0.0 if i == j else 1000.0 for j in range(size)] for i in range(size)
        ]
        durations = [
            [0.0 if i == j else 600.0 for j in range(size)] for i in range(size)
        ]
        return distances, durations

    monkeypatch.setattr(nodes, "MCPClient", FakeMCPClient)
    monkeypatch.setattr(nodes, "_fetch_matrix", fake_fetch)

    updated, notes = await nodes._apply_routes(
        [_two_activity_day(16), _two_activity_day(17)]
    )

    assert len(FakeMCPClient.instances) == 1
    assert FakeMCPClient.instances[0].exited is True
    assert len(requests) == 2
    assert updated[0].activities[1].travel_distance_km == 1.0
    assert updated[0].activities[1].travel_duration_minutes == 10
    assert updated[1].activities[1].travel_distance_km == 1.0
    assert any("2 route(s) calculated" in note for note in notes)


@pytest.mark.asyncio
async def test_apply_routes_only_uses_consecutive_pairs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeMCPClient.instances = []

    async def fake_fetch(
        client: Any, coordinates: list[tuple[float, float]]
    ) -> tuple[list[list[float]], list[list[float]]]:
        return (
            [
                [0.0, 1000.0, 999999.0],
                [1000.0, 0.0, 1000.0],
                [999999.0, 1000.0, 0.0],
            ],
            [
                [0.0, 600.0, 999999.0],
                [600.0, 0.0, 600.0],
                [999999.0, 600.0, 0.0],
            ],
        )

    monkeypatch.setattr(nodes, "MCPClient", FakeMCPClient)
    monkeypatch.setattr(nodes, "_fetch_matrix", fake_fetch)

    day = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[
            ItineraryActivity(
                name="A",
                category="c",
                latitude=51.5,
                longitude=-0.1,
                coordinates_verified=True,
            ),
            ItineraryActivity(
                name="B",
                category="c",
                latitude=51.6,
                longitude=-0.2,
                coordinates_verified=True,
            ),
            ItineraryActivity(
                name="C",
                category="c",
                latitude=51.7,
                longitude=-0.3,
                coordinates_verified=True,
            ),
        ],
    )

    updated, _ = await nodes._apply_routes([day])

    assert updated[0].activities[1].travel_distance_km == 1.0
    assert updated[0].activities[2].travel_distance_km == 1.0


@pytest.mark.asyncio
async def test_apply_routes_reports_missing_coordinates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeMCPClient.instances = []
    monkeypatch.setattr(nodes, "MCPClient", FakeMCPClient)

    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[
                ItineraryActivity(name="A", category="c"),
                ItineraryActivity(name="B", category="c"),
            ],
        )
    ]

    _, notes = await nodes._apply_routes(days)

    assert FakeMCPClient.instances == []
    assert any("no two consecutive activities" in note for note in notes)


@pytest.mark.asyncio
async def test_apply_routes_matrix_failure_preserves_activities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeMCPClient.instances = []

    async def failing_fetch(
        client: Any, coordinates: list[tuple[float, float]]
    ) -> tuple[list[list[float]], list[list[float]]]:
        raise RuntimeError("ors down")

    monkeypatch.setattr(nodes, "MCPClient", FakeMCPClient)
    monkeypatch.setattr(nodes, "_fetch_matrix", failing_fetch)

    updated, notes = await nodes._apply_routes([_two_activity_day()])

    assert len(updated[0].activities) == 2
    assert updated[0].activities[1].travel_distance_km is None
    assert any("Distance matrix request failed" in note for note in notes)
    assert FakeMCPClient.instances[0].exited is True


def test_parse_matrix_handles_valid_missing_and_malformed() -> None:
    class Result:
        def __init__(self, text: str) -> None:
            self.content = [SimpleNamespace(text=text)]

    valid = Result(
        '{"distances": [[0, 1000], [1000, 0]], "durations": [[0, 600], [600, 0]]}'
    )
    assert nodes._parse_matrix(valid) == (
        [[0, 1000], [1000, 0]],
        [[0, 600], [600, 0]],
    )
    assert nodes._parse_matrix(Result('{"distances": [[0, 1]]}')) is None
    assert nodes._parse_matrix(Result('{"distances": [], "durations": []}')) is None
    assert nodes._parse_matrix(Result("not json")) is None


@pytest.mark.asyncio
async def test_itinerary_correction_respects_max_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalid = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[ItineraryActivity(name="NoTime", category="c")],
            )
        ]
    )
    attempts = {"count": 0}

    class SequenceAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            attempts["count"] += 1
            return {"structured_response": invalid}

    async def fake_create() -> Any:
        return SequenceAgent()

    async def no_routes(days: Any) -> tuple[Any, list[str]]:
        return days, []

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "_apply_routes", no_routes)

    state = create_initial_state(make_request())
    state["places"] = destination_response().places

    result = await nodes.itinerary_agent(state)

    assert attempts["count"] == 1 + nodes.MAX_ITINERARY_CORRECTIONS
    assert any("Unresolved itinerary issue" in note for note in result["notes"])


def _place(
    name: str,
    category: str,
    *,
    rating: float | None = None,
    description: str | None = None,
) -> Place:
    return Place(
        name=name,
        category=category,
        latitude=51.5,
        longitude=-0.1,
        rating=rating,
        description=description,
    )


def test_destination_prompt_includes_interests() -> None:
    request = make_request().model_copy(update={"interests": ["history", "museums"]})

    prompt = nodes._destination_prompt(request)

    assert "history" in prompt
    assert "museums" in prompt


def test_select_places_ranks_small_result_sets() -> None:
    places = [
        _place("Random Sculpture", "tourism.attraction.artwork", rating=4.9),
        _place(
            "History Museum",
            "tourism.attraction",
            rating=3.0,
            description="history museum",
        ),
    ]

    selected = nodes._select_places(places, ["history"])

    assert selected[0].name == "History Museum"


def test_select_places_prefers_interest_over_artwork() -> None:
    places = [
        _place("Untitled Sculpture", "tourism.attraction.artwork", rating=5.0),
        _place("War Memorial", "tourism.attraction.artwork", rating=4.8),
        _place(
            "City Art Gallery",
            "tourism.attraction",
            rating=3.5,
            description="museum gallery",
        ),
    ]

    selected = nodes._select_places(places, ["museum"])

    assert selected[0].name == "City Art Gallery"
    names = [place.name for place in selected]
    assert "Untitled Sculpture" not in names
    assert "War Memorial" not in names


def test_select_places_excludes_generic_artwork() -> None:
    places = [
        _place("Random Sculpture", "tourism.attraction.artwork", rating=5.0),
        _place("Local Museum", "tourism.attraction", rating=3.0),
        _place("Nice Park", "leisure.park", rating=3.0),
    ]

    selected = nodes._select_places(places, [])

    names = [place.name for place in selected]
    assert "Random Sculpture" not in names
    assert set(names) == {"Local Museum", "Nice Park"}


def test_select_places_keeps_artwork_matching_interest() -> None:
    places = [
        _place(
            "Modern Sculpture Garden",
            "tourism.attraction.artwork",
            rating=4.0,
            description="sculpture park",
        ),
        _place("Old Museum", "tourism.attraction", rating=3.0),
    ]

    selected = nodes._select_places(places, ["sculpture"])

    assert selected[0].name == "Modern Sculpture Garden"


def test_select_places_preserves_category_diversity() -> None:
    places = [
        _place(f"Attraction {index}", "tourism.attraction", rating=4.0)
        for index in range(10)
    ]
    places += [
        _place(f"Restaurant {index}", "catering.restaurant", rating=3.0)
        for index in range(10)
    ]

    selected = nodes._select_places(places, [], limit=5)

    assert {place.category for place in selected} == {
        "tourism.attraction",
        "catering.restaurant",
    }


def test_backfill_populates_coordinates_from_matching_place() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[
                ItineraryActivity(name="Tower of London", category="tourism.attraction")
            ],
        )
    ]
    places = [
        Place(
            name="Tower of London",
            category="tourism.attraction",
            latitude=51.5081,
            longitude=-0.0759,
        )
    ]

    updated, notes = nodes._backfill_activity_coordinates(days, places)

    assert updated[0].activities[0].latitude == 51.5081
    assert updated[0].activities[0].longitude == -0.0759
    assert notes == []


def test_backfill_matches_names_case_insensitively_and_normalised() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[ItineraryActivity(name="  TOWER   of london ", category="c")],
        )
    ]
    places = [
        Place(name="Tower of London", category="c", latitude=51.5, longitude=-0.1)
    ]

    updated, notes = nodes._backfill_activity_coordinates(days, places)

    assert updated[0].activities[0].latitude == 51.5
    assert notes == []


def test_backfill_replaces_llm_coordinates_with_researched() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[
                ItineraryActivity(
                    name="Tower of London",
                    category="c",
                    latitude=10.0,
                    longitude=20.0,
                )
            ],
        )
    ]
    places = [
        Place(name="Tower of London", category="c", latitude=51.5, longitude=-0.1)
    ]

    updated, _ = nodes._backfill_activity_coordinates(days, places)

    assert updated[0].activities[0].latitude == 51.5
    assert updated[0].activities[0].longitude == -0.1


def test_backfill_preserves_coordinates_when_place_has_none() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[
                ItineraryActivity(
                    name="Tower of London",
                    category="c",
                    latitude=10.0,
                    longitude=20.0,
                )
            ],
        )
    ]
    place = Place.model_construct(
        name="Tower of London",
        category="c",
        latitude=None,
        longitude=None,
    )

    updated, _ = nodes._backfill_activity_coordinates(days, [place])

    assert updated[0].activities[0].latitude == 10.0
    assert updated[0].activities[0].longitude == 20.0


def test_backfill_leaves_unmatched_activities_without_coordinates() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[ItineraryActivity(name="Mystery Spot", category="c")],
        )
    ]

    updated, notes = nodes._backfill_activity_coordinates(days, [])

    assert updated[0].activities[0].latitude is None
    assert updated[0].activities[0].longitude is None
    assert any("Mystery Spot" in note for note in notes)


@pytest.mark.asyncio
async def test_itinerary_agent_backfills_coordinates_before_routes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeMCPClient.instances = []
    matrix_calls: list[list[tuple[float, float]]] = []

    response = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00",
                        end_time="10:00",
                        name="Tower of London",
                        category="tourism.attraction",
                    ),
                    ItineraryActivity(
                        time="10:30",
                        end_time="11:30",
                        name="British Museum",
                        category="tourism.attraction",
                    ),
                ],
            )
        ]
    )

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return {"structured_response": response}

    async def fake_create() -> Any:
        return FakeAgent()

    async def fake_fetch(
        client: Any, coordinates: list[tuple[float, float]]
    ) -> tuple[list[list[float]], list[list[float]]]:
        matrix_calls.append(list(coordinates))
        size = len(coordinates)
        return (
            [[0.0 if i == j else 1000.0 for j in range(size)] for i in range(size)],
            [[0.0 if i == j else 600.0 for j in range(size)] for i in range(size)],
        )

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "MCPClient", FakeMCPClient)
    monkeypatch.setattr(nodes, "_fetch_matrix", fake_fetch)

    state = create_initial_state(make_request())
    state["places"] = [
        Place(
            name="Tower of London",
            category="tourism.attraction",
            latitude=51.5081,
            longitude=-0.0759,
            coordinates_verified=True,
        ),
        Place(
            name="British Museum",
            category="tourism.attraction",
            latitude=51.5194,
            longitude=-0.1270,
            coordinates_verified=True,
        ),
    ]

    result = await nodes.itinerary_agent(state)

    assert matrix_calls == [[(51.5081, -0.0759), (51.5194, -0.1270)]]
    day = next(day for day in result["itinerary"] if day.date == date(2026, 12, 16))
    assert day.activities[0].latitude == 51.5081
    assert day.activities[1].travel_distance_km == 1.0
    assert day.activities[1].travel_duration_minutes == 10


@pytest.mark.asyncio
async def test_itinerary_agent_drops_llm_route_status_notes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00",
                        end_time="10:00",
                        name="Tower of London",
                        category="tourism.attraction",
                    )
                ],
            )
        ],
        notes=[
            "No distance matrix or direction tools were executed as coordinates "
            "were mapped from the research dataset."
        ],
    )

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return {"structured_response": response}

    async def fake_create() -> Any:
        return FakeAgent()

    async def no_routes(days: Any) -> tuple[Any, list[str]]:
        return days, ["Route calculation: 1 itinerary activities processed."]

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "_apply_routes", no_routes)

    state = create_initial_state(make_request())
    state["places"] = destination_response().places

    result = await nodes.itinerary_agent(state)

    assert not any("distance matrix" in note.lower() for note in result["notes"])
    assert any("Route calculation" in note for note in result["notes"])


@pytest.mark.asyncio
async def test_itinerary_correction_revalidates_with_flight_constraints(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flights = [
        FlightOption(
            airline="LOT",
            departure_airport="WAW",
            arrival_airport="LHR",
            departure_at=datetime(2026, 12, 15, 6, 0),
            arrival_at=datetime(2026, 12, 15, 9, 0),
            duration_minutes=180,
            stops=0,
            price=Decimal("500"),
            currency="PLN",
        )
    ]
    invalid = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 15),
                title="Arrival",
                activities=[
                    ItineraryActivity(
                        time="09:30", end_time="11:00", name="TooEarly", category="c"
                    )
                ],
            )
        ]
    )
    attempts = {"count": 0}

    class SequenceAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            attempts["count"] += 1
            return {"structured_response": invalid}

    async def fake_create() -> Any:
        return SequenceAgent()

    async def no_routes(days: Any) -> tuple[Any, list[str]]:
        return days, []

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "_apply_routes", no_routes)

    state = create_initial_state(make_request())
    state["flight_options"] = flights

    result = await nodes.itinerary_agent(state)

    assert attempts["count"] == 1 + nodes.MAX_ITINERARY_CORRECTIONS
    assert any("arrival buffer" in note for note in result["notes"])


def test_backfill_matches_transit_prefixed_activity_names() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[
                ItineraryActivity(name="Walk to Tower of London", category="c")
            ],
        )
    ]
    places = [
        Place(name="Tower of London", category="c", latitude=51.5081, longitude=-0.0759)
    ]

    updated, notes = nodes._backfill_activity_coordinates(days, places)

    assert updated[0].activities[0].latitude == 51.5081
    assert updated[0].activities[0].longitude == -0.0759
    assert notes == []


def test_backfill_does_not_partial_match() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[ItineraryActivity(name="Tower", category="c")],
        )
    ]
    places = [
        Place(name="Tower of London", category="c", latitude=51.5081, longitude=-0.0759)
    ]

    updated, notes = nodes._backfill_activity_coordinates(days, places)

    assert updated[0].activities[0].latitude is None
    assert any("Tower" in note for note in notes)


class _SequenceFakeAgent:
    def __init__(self, responses: list[ItineraryResponse]) -> None:
        self._responses = responses
        self.calls = 0

    async def ainvoke(self, _input: Any) -> dict[str, Any]:
        index = min(self.calls, len(self._responses) - 1)
        self.calls += 1
        return {"structured_response": self._responses[index]}


def make_research_state() -> TravelState:
    """A state with enough research to run the Itinerary Agent, no places."""
    state = create_initial_state(make_request())
    state["weather"] = destination_response().weather
    return state


@pytest.mark.asyncio
async def test_itinerary_agent_validates_with_route_durations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00", end_time="10:00", name="A", category="c"
                    ),
                    ItineraryActivity(
                        time="10:05", end_time="11:00", name="B", category="c"
                    ),
                ],
            )
        ]
    )

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return {"structured_response": response}

    async def fake_apply(days: Any) -> tuple[Any, list[str]]:
        updated = [day.model_copy(deep=True) for day in days]
        for day in updated:
            if len(day.activities) > 1:
                day.activities[1] = day.activities[1].model_copy(
                    update={"travel_duration_minutes": 10}
                )
        return updated, []

    async def fake_create() -> Any:
        return FakeAgent()

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "_apply_routes", fake_apply)

    result = await nodes.itinerary_agent(make_research_state())

    assert any("overlaps" in note for note in result["notes"])


@pytest.mark.asyncio
async def test_itinerary_agent_recalculates_routes_each_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalid = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[ItineraryActivity(name="NoTime", category="c")],
            )
        ]
    )
    route_calls = {"count": 0}

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return {"structured_response": invalid}

    async def fake_apply(days: Any) -> tuple[Any, list[str]]:
        route_calls["count"] += 1
        return days, []

    async def fake_create() -> Any:
        return FakeAgent()

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "_apply_routes", fake_apply)

    await nodes.itinerary_agent(make_research_state())

    # Initial pass + one per correction attempt + a final pass because
    # finalization dropped the invalid activity (the itinerary changed).
    assert route_calls["count"] == 1 + nodes.MAX_ITINERARY_CORRECTIONS + 1


@pytest.mark.asyncio
async def test_itinerary_agent_skips_route_recalculation_when_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    valid = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00", end_time="10:00", name="A", category="c"
                    ),
                    ItineraryActivity(
                        time="11:00", end_time="12:00", name="B", category="c"
                    ),
                ],
            )
        ]
    )
    route_calls = {"count": 0}

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return {"structured_response": valid}

    async def fake_apply(days: Any) -> tuple[Any, list[str]]:
        route_calls["count"] += 1
        return days, []

    async def fake_create() -> Any:
        return FakeAgent()

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "_apply_routes", fake_apply)

    await nodes.itinerary_agent(make_research_state())

    # Finalization changed nothing, so routes are not recalculated again.
    assert route_calls["count"] == 1


@pytest.mark.asyncio
async def test_itinerary_agent_preserves_coordinates_from_correction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    initial = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00", end_time="11:00", name="A", category="c"
                    ),
                    ItineraryActivity(
                        time="10:00", end_time="12:00", name="B", category="c"
                    ),
                ],
            )
        ]
    )
    corrected = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00",
                        end_time="10:00",
                        name="A",
                        category="c",
                        latitude=1.0,
                        longitude=2.0,
                    ),
                    ItineraryActivity(
                        time="11:00",
                        end_time="12:00",
                        name="B",
                        category="c",
                        latitude=3.0,
                        longitude=4.0,
                    ),
                ],
            )
        ]
    )
    sequence = _SequenceFakeAgent([initial, corrected])

    async def fake_create() -> Any:
        return sequence

    async def no_routes(days: Any) -> tuple[Any, list[str]]:
        return days, []

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "_apply_routes", no_routes)

    result = await nodes.itinerary_agent(make_research_state())

    assert sequence.calls == 2
    day = next(day for day in result["itinerary"] if day.date == date(2026, 12, 16))
    coordinates = {
        activity.name: (activity.latitude, activity.longitude)
        for activity in day.activities
    }
    assert coordinates["A"] == (1.0, 2.0)
    assert coordinates["B"] == (3.0, 4.0)


@pytest.mark.asyncio
async def test_itinerary_agent_filters_model_route_claims(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00",
                        end_time="10:00",
                        name="Tower of London",
                        category="c",
                    )
                ],
            )
        ],
        notes=[
            "All travel distances and durations were calculated using OpenRouteService."
        ],
    )

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return {"structured_response": response}

    async def fake_create() -> Any:
        return FakeAgent()

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)

    result = await nodes.itinerary_agent(make_research_state())

    assert not any("openrouteservice" in note.lower() for note in result["notes"])
    assert any("0 route(s) calculated" in note for note in result["notes"])


@pytest.mark.asyncio
async def test_itinerary_agent_ors_failure_is_graceful(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00",
                        end_time="10:00",
                        name="A",
                        category="c",
                        latitude=51.5,
                        longitude=-0.1,
                    ),
                    ItineraryActivity(
                        time="10:30",
                        end_time="11:00",
                        name="B",
                        category="c",
                        latitude=51.6,
                        longitude=-0.2,
                    ),
                ],
            )
        ]
    )

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return {"structured_response": response}

    async def fake_create() -> Any:
        return FakeAgent()

    async def failing_fetch(
        client: Any, coordinates: list[tuple[float, float]]
    ) -> tuple[list[list[float]], list[list[float]]]:
        raise RuntimeError("ors down")

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "MCPClient", FakeMCPClient)
    monkeypatch.setattr(nodes, "_fetch_matrix", failing_fetch)

    state = make_research_state()
    state["places"] = [
        Place(
            name="A",
            category="c",
            latitude=51.5,
            longitude=-0.1,
            coordinates_verified=True,
        ),
        Place(
            name="B",
            category="c",
            latitude=51.6,
            longitude=-0.2,
            coordinates_verified=True,
        ),
    ]

    result = await nodes.itinerary_agent(state)

    day = next(day for day in result["itinerary"] if day.date == date(2026, 12, 16))
    assert [activity.name for activity in day.activities] == ["A", "B"]
    assert any("Distance matrix request failed" in note for note in result["notes"])


def _search_messages(
    *, tool_name: str, categories: list[str] | None, feature: dict[str, Any]
) -> list[Any]:
    args = {"radius": 1000}
    if categories is not None:
        args["categories"] = categories
    return [
        AIMessage(
            content="",
            tool_calls=[
                {"name": tool_name, "args": args, "id": "c1", "type": "tool_call"}
            ],
        ),
        ToolMessage(
            content=json.dumps({"type": "FeatureCollection", "features": [feature]}),
            tool_call_id="c1",
            name=tool_name,
        ),
    ]


def _museum_feature() -> dict[str, Any]:
    return {
        "type": "Feature",
        "properties": {
            "name": "Kirkaldy Testing Museum",
            "lat": 51.5,
            "lon": -0.1,
            "categories": ["entertainment.museum"],
            "place_id": "p1",
        },
    }


@pytest.mark.asyncio
async def test_destination_node_prefers_deterministic_places(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = DestinationResponse(
        places=[
            Place(
                name="Kirkaldy Testing Museum",
                category="catering.restaurant",
                latitude=9.9,
                longitude=9.9,
                rating=4.4,
            )
        ],
        weather=destination_response().weather,
        notes=["destination note"],
    )
    messages = _search_messages(
        tool_name="search_places",
        categories=["entertainment.museum"],
        feature=_museum_feature(),
    )
    result_payload = {"structured_response": response, "messages": messages}

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return result_payload

    async def fake_create() -> Any:
        return FakeAgent()

    monkeypatch.setattr(nodes, "create_destination_agent", fake_create)

    out = await nodes.destination_agent(create_initial_state(make_request()))

    place = out["places"][0]
    assert place.category == "entertainment.museum"
    assert (place.latitude, place.longitude) == (51.5, -0.1)
    assert place.rating == 4.4


@pytest.mark.asyncio
async def test_destination_node_drops_places_not_in_tool_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = DestinationResponse(
        places=[
            Place(
                name="Kirkaldy Testing Museum",
                category="catering.restaurant",
                latitude=9.9,
                longitude=9.9,
            ),
            Place(
                name="Ghost Place",
                category="tourism.attraction",
                latitude=1.0,
                longitude=1.0,
            ),
        ],
        weather=destination_response().weather,
    )
    messages = _search_messages(
        tool_name="search_places",
        categories=["entertainment.museum"],
        feature=_museum_feature(),
    )
    result_payload = {"structured_response": response, "messages": messages}

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return result_payload

    async def fake_create() -> Any:
        return FakeAgent()

    monkeypatch.setattr(nodes, "create_destination_agent", fake_create)

    out = await nodes.destination_agent(create_initial_state(make_request()))

    assert [place.name for place in out["places"]] == ["Kirkaldy Testing Museum"]


@pytest.mark.asyncio
async def test_destination_node_falls_back_without_tool_places(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = DestinationResponse(
        places=[
            Place(
                name="Model Only Place",
                category="tourism.attraction",
                latitude=51.5,
                longitude=-0.1,
            )
        ],
        weather=destination_response().weather,
    )
    result_payload = {"structured_response": response}

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return result_payload

    async def fake_create() -> Any:
        return FakeAgent()

    monkeypatch.setattr(nodes, "create_destination_agent", fake_create)

    out = await nodes.destination_agent(create_initial_state(make_request()))

    assert [place.name for place in out["places"]] == ["Model Only Place"]


@pytest.mark.asyncio
async def test_destination_node_falls_back_when_search_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = DestinationResponse(
        places=[
            Place(
                name="Model Only Place",
                category="tourism.attraction",
                latitude=51.5,
                longitude=-0.1,
            )
        ],
        weather=destination_response().weather,
    )
    messages = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "search_places",
                    "args": {"radius": 1000},
                    "id": "c1",
                    "type": "tool_call",
                }
            ],
        ),
        ToolMessage(
            content="search failed",
            tool_call_id="c1",
            name="search_places",
            status="error",
        ),
    ]
    result_payload = {"structured_response": response, "messages": messages}

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return result_payload

    async def fake_create() -> Any:
        return FakeAgent()

    monkeypatch.setattr(nodes, "create_destination_agent", fake_create)

    out = await nodes.destination_agent(create_initial_state(make_request()))

    assert [place.name for place in out["places"]] == ["Model Only Place"]
    assert any("failed" in note.lower() for note in out["notes"])


@pytest.mark.asyncio
async def test_destination_node_discards_llm_places_when_results_unusable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = DestinationResponse(
        places=[
            Place(
                name="Model Only Place",
                category="tourism.attraction",
                latitude=51.5,
                longitude=-0.1,
            )
        ],
        weather=destination_response().weather,
    )
    unusable = {
        "type": "Feature",
        "properties": {
            "name": "No Category",
            "lat": 51.5,
            "lon": -0.1,
            "categories": [],
        },
    }
    messages = _search_messages(
        tool_name="search_places", categories=None, feature=unusable
    )
    result_payload = {"structured_response": response, "messages": messages}

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return result_payload

    async def fake_create() -> Any:
        return FakeAgent()

    monkeypatch.setattr(nodes, "create_destination_agent", fake_create)

    out = await nodes.destination_agent(create_initial_state(make_request()))

    assert out["places"] == []
    assert any("discarded" in note for note in out["notes"])


def test_backfill_corrects_activity_category_from_place() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[
                ItineraryActivity(
                    name="Kirkaldy Testing Museum",
                    category="catering.restaurant",
                )
            ],
        )
    ]
    places = [
        Place(
            name="Kirkaldy Testing Museum",
            category="entertainment.museum",
            latitude=51.5,
            longitude=-0.1,
        )
    ]

    updated, notes = nodes._backfill_activity_coordinates(days, places)

    activity = updated[0].activities[0]
    assert activity.category == "entertainment.museum"
    assert (activity.latitude, activity.longitude) == (51.5, -0.1)
    assert notes == []


def test_backfill_corrects_category_and_replaces_coordinates() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[
                ItineraryActivity(
                    name="Kirkaldy Testing Museum",
                    category="catering.restaurant",
                    latitude=10.0,
                    longitude=20.0,
                )
            ],
        )
    ]
    places = [
        Place(
            name="Kirkaldy Testing Museum",
            category="entertainment.museum",
            latitude=51.5,
            longitude=-0.1,
        )
    ]

    updated, _ = nodes._backfill_activity_coordinates(days, places)

    activity = updated[0].activities[0]
    assert activity.category == "entertainment.museum"
    assert (activity.latitude, activity.longitude) == (51.5, -0.1)


def test_backfill_leaves_unmatched_activity_unchanged() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[
                ItineraryActivity(name="Mystery Cafe", category="catering.restaurant")
            ],
        )
    ]

    updated, notes = nodes._backfill_activity_coordinates(days, [])

    activity = updated[0].activities[0]
    assert activity.category == "catering.restaurant"
    assert activity.latitude is None
    assert any("Mystery Cafe" in note for note in notes)


def test_itinerary_prompt_includes_meal_scheduling() -> None:
    prompt = nodes._itinerary_prompt(create_initial_state(make_request()))

    assert "meal_period" in prompt
    assert "at most one restaurant per meal period" in prompt.lower()


def test_itinerary_prompt_mentions_unknown_flight_handling() -> None:
    prompt = nodes._itinerary_prompt(create_initial_state(make_request()))

    assert "genuinely unknown" in prompt.lower()
    assert "keep the departure day free" in prompt.lower()


@pytest.mark.asyncio
async def test_itinerary_correction_receives_return_day_issue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalid = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 17),
                title="Departure",
                activities=[
                    ItineraryActivity(
                        time="12:00",
                        end_time="13:00",
                        name="Gallery",
                        category="tourism.attraction",
                    )
                ],
            )
        ]
    )
    corrected = ItineraryResponse(
        days=[ItineraryDay(date=date(2026, 12, 17), title="Departure", activities=[])]
    )
    prompts: list[str] = []

    class CapturingAgent:
        async def ainvoke(self, payload: Any) -> dict[str, Any]:
            prompts.append(json.dumps(payload, default=str))
            response = invalid if len(prompts) == 1 else corrected
            return {"structured_response": response}

    async def fake_create() -> Any:
        return CapturingAgent()

    async def no_routes(days: Any) -> tuple[Any, list[str]]:
        return days, []

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "_apply_routes", no_routes)

    result = await nodes.itinerary_agent(make_research_state())

    assert any("kept free" in prompt for prompt in prompts)
    day = next(day for day in result["itinerary"] if day.date == date(2026, 12, 17))
    assert day.activities == []


def _geo_place(
    name: str,
    latitude: float,
    longitude: float,
    *,
    category: str = "tourism.attraction",
    rating: float | None = 4.0,
    description: str | None = None,
) -> Place:
    return Place(
        name=name,
        category=category,
        latitude=latitude,
        longitude=longitude,
        rating=rating,
        description=description,
    )


def test_relevance_score_interest_outweighs_rating() -> None:
    terms = nodes._interest_terms(["museum"])
    relevant = _place(
        "City Museum", "tourism.attraction", rating=2.0, description="museum"
    )
    irrelevant = _place("Famous Landmark", "tourism.attraction", rating=5.0)

    assert nodes._relevance_score(relevant, terms) > nodes._relevance_score(
        irrelevant, terms
    )


def test_interest_matching_is_word_boundary_aware() -> None:
    terms = nodes._interest_terms(["art"])

    assert (
        nodes._matches_interest(_place("Old Quarter", "tourism.attraction"), terms)
        is False
    )
    assert (
        nodes._matches_interest(_place("Art Gallery", "entertainment.museum"), terms)
        is True
    )


def test_interest_category_mapping_matches_supported_categories() -> None:
    terms = nodes._interest_terms(["dining"])
    place = _place("Bistro", "catering.restaurant")

    assert "dining" not in f"{place.name} {place.category}".lower()
    assert nodes._matches_interest(place, terms) is True


def test_broad_interest_does_not_match_all_attractions() -> None:
    terms = nodes._interest_terms(["history"])

    assert (
        nodes._matches_interest(_place("City Park", "tourism.attraction"), terms)
        is False
    )


def test_select_places_without_interests_uses_rating_and_category() -> None:
    places = [
        _place("Low Restaurant", "catering.restaurant", rating=1.0),
        _place("Top Museum", "entertainment.museum", rating=5.0),
    ]

    selection = nodes._select_places_detailed(places, [])

    assert [place.name for place in selection.places] == [
        "Top Museum",
        "Low Restaurant",
    ]


def test_missing_rating_is_not_disqualified() -> None:
    places = [
        _geo_place(
            "Unrated Museum", 51.5, -0.1, category="entertainment.museum", rating=None
        )
    ]

    selection = nodes._select_places_detailed(places, [])

    assert [place.name for place in selection.places] == ["Unrated Museum"]


def test_select_places_prefers_nearby_over_distant_outlier() -> None:
    places = [
        _geo_place("A Best", 51.500, -0.100, rating=5.0),
        _geo_place("C Far", 51.800, -0.100, rating=4.9),
        _geo_place("B Near", 51.501, -0.101, rating=4.8),
    ]

    selection = nodes._select_places_detailed(places, [])

    assert [place.name for place in selection.places] == ["A Best", "B Near", "C Far"]
    assert selection.clusters == [0, 0, 1]


def test_select_places_deduplicates_by_name_and_coordinates() -> None:
    places = [
        _geo_place("Tower", 51.5000, -0.1000),
        _geo_place("tower", 51.50004, -0.10004),
    ]

    selection = nodes._select_places_detailed(places, [])

    assert [place.name for place in selection.places] == ["Tower"]
    assert selection.excluded_duplicates == 1


def test_select_places_does_not_pad_with_irrelevant_places() -> None:
    places = [_place("Only Museum", "entertainment.museum", rating=4.0)]
    places += [
        _place(f"Sculpture {index}", "tourism.attraction.artwork", rating=5.0)
        for index in range(5)
    ]

    selection = nodes._select_places_detailed(places, [])

    assert [place.name for place in selection.places] == ["Only Museum"]


def test_select_places_falls_back_when_all_filtered() -> None:
    places = [_place("Random Sculpture", "tourism.attraction.artwork", rating=5.0)]

    selection = nodes._select_places_detailed(places, [])

    assert selection.fallback_used is True
    assert [place.name for place in selection.places] == ["Random Sculpture"]
    assert any("fell back" in note for note in selection.notes())


def test_select_places_notes_report_diagnostics() -> None:
    places = [
        _place("Museum", "entertainment.museum", rating=4.0),
        _place("museum", "entertainment.museum", rating=4.0),
        _place("Sculpture", "tourism.attraction.artwork", rating=5.0),
    ]

    selection = nodes._select_places_detailed(places, [])
    notes = selection.notes()

    assert selection.excluded_duplicates == 1
    assert any("Place selection:" in note for note in notes)
    assert any("duplicates removed" in note for note in notes)


def test_place_summary_includes_area_only_when_provided() -> None:
    place = _place("Museum", "entertainment.museum")

    assert nodes._place_summary(place, 2)["area"] == 2
    assert "area" not in nodes._place_summary(place)


def test_itinerary_prompt_includes_area_identifiers() -> None:
    state = create_initial_state(make_request())
    state["places"] = [
        _place("Museum", "entertainment.museum", rating=4.0),
        _place("Gallery", "tourism.attraction", rating=3.0),
    ]

    prompt = nodes._itinerary_prompt(state)

    assert '"area"' in prompt


def test_travel_note_renders_both_values() -> None:
    activity = ItineraryActivity(
        name="X",
        category="c",
        travel_duration_minutes=12,
        travel_distance_km=0.87,
    )

    assert nodes._travel_note(activity) == "↳ 12 min · 0.9 km walk"


def test_travel_note_omits_when_both_values_missing() -> None:
    assert nodes._travel_note(ItineraryActivity(name="X", category="c")) == ""


def test_travel_note_shows_single_value() -> None:
    assert (
        nodes._travel_note(
            ItineraryActivity(name="X", category="c", travel_duration_minutes=5)
        )
        == "↳ 5 min walk"
    )
    assert (
        nodes._travel_note(
            ItineraryActivity(name="X", category="c", travel_distance_km=1.2)
        )
        == "↳ 1.2 km walk"
    )


def test_travel_note_shows_zero_values() -> None:
    activity = ItineraryActivity(
        name="X",
        category="c",
        travel_duration_minutes=0,
        travel_distance_km=0.0,
    )

    assert nodes._travel_note(activity) == "↳ 0 min · 0.0 km walk"


def test_day_walking_total_sums_complete_day() -> None:
    day = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[
            ItineraryActivity(name="A", category="c"),
            ItineraryActivity(
                name="B",
                category="c",
                travel_duration_minutes=12,
                travel_distance_km=0.9,
            ),
            ItineraryActivity(
                name="C",
                category="c",
                travel_duration_minutes=8,
                travel_distance_km=0.4,
            ),
        ],
    )

    assert nodes._day_walking_total(day) == (1.3, 20)


def test_day_walking_total_is_none_when_incomplete() -> None:
    partial = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[
            ItineraryActivity(name="A", category="c"),
            ItineraryActivity(
                name="B",
                category="c",
                travel_duration_minutes=12,
                travel_distance_km=0.9,
            ),
            ItineraryActivity(name="C", category="c"),
        ],
    )
    single = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[ItineraryActivity(name="A", category="c")],
    )
    empty = ItineraryDay(date=date(2026, 12, 16), title="Day", activities=[])

    assert nodes._day_walking_total(partial) is None
    assert nodes._day_walking_total(single) is None
    assert nodes._day_walking_total(empty) is None


def test_day_walking_total_counts_zero_legs() -> None:
    day = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[
            ItineraryActivity(name="A", category="c"),
            ItineraryActivity(
                name="B",
                category="c",
                travel_duration_minutes=0,
                travel_distance_km=0.0,
            ),
        ],
    )

    assert nodes._day_walking_total(day) == (0.0, 0)


def test_format_plan_renders_travel_and_daily_total() -> None:
    plan = TravelPlan(
        request=make_request(),
        itinerary=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00", end_time="10:00", name="A", category="c"
                    ),
                    ItineraryActivity(
                        time="10:30",
                        end_time="11:30",
                        name="B",
                        category="c",
                        travel_duration_minutes=12,
                        travel_distance_km=0.9,
                    ),
                    ItineraryActivity(
                        time="12:00",
                        end_time="13:00",
                        name="C",
                        category="c",
                        travel_duration_minutes=8,
                        travel_distance_km=0.4,
                    ),
                ],
            )
        ],
        currency="PLN",
    )

    text = nodes._format_plan(plan)

    assert "↳ 12 min · 0.9 km walk" in text
    assert "↳ 8 min · 0.4 km walk" in text
    assert "Walking total: 1.3 km · 20 min" in text


def test_format_plan_omits_route_lines_and_partial_total() -> None:
    plan = TravelPlan(
        request=make_request(),
        itinerary=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(name="A", category="c"),
                    ItineraryActivity(
                        name="B",
                        category="c",
                        travel_duration_minutes=12,
                        travel_distance_km=0.9,
                    ),
                    ItineraryActivity(name="C", category="c"),
                ],
            )
        ],
        currency="PLN",
    )

    text = nodes._format_plan(plan)

    assert "↳ 12 min · 0.9 km walk" in text
    assert "Walking total" not in text


@pytest.mark.asyncio
async def test_apply_routes_clears_stale_route_fields() -> None:
    day = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[
            ItineraryActivity(name="A", category="c"),
            ItineraryActivity(
                name="B",
                category="c",
                travel_duration_minutes=99,
                travel_distance_km=9.9,
            ),
        ],
    )

    updated, _ = await nodes._apply_routes([day])

    assert updated[0].activities[1].travel_distance_km is None
    assert updated[0].activities[1].travel_duration_minutes is None


def test_dedupe_notes_preserves_order() -> None:
    assert nodes._dedupe_notes(["a", "b", "a", "c", "b", "a"]) == ["a", "b", "c"]


@pytest.mark.asyncio
async def test_itinerary_notes_not_duplicated_across_corrections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    overlapping = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00", end_time="11:00", name="A", category="c"
                    ),
                    ItineraryActivity(
                        time="10:00", end_time="12:00", name="B", category="c"
                    ),
                ],
            )
        ]
    )
    fixed = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00", end_time="10:00", name="A", category="c"
                    ),
                    ItineraryActivity(
                        time="11:00", end_time="12:00", name="B", category="c"
                    ),
                ],
            )
        ]
    )
    sequence = _SequenceFakeAgent([overlapping, fixed])

    async def fake_create() -> Any:
        return sequence

    async def no_routes(days: Any) -> tuple[Any, list[str]]:
        return days, []

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "_apply_routes", no_routes)

    result = await nodes.itinerary_agent(make_research_state())
    notes = result["notes"]

    # A correction actually happened.
    assert sequence.calls >= 2
    # Flight and per-day notes are not duplicated between passes.
    assert sum("No flight options were found" in note for note in notes) == 1
    assert (
        sum("No activities were planned for 2026-12-15" in note for note in notes) == 1
    )
    # The resolved overlap is not reported as unresolved and leaves no trace.
    assert not any("Unresolved itinerary issue" in note for note in notes)
    assert not any("overlaps" in note for note in notes)
    # The corrected itinerary is kept.
    day = next(day for day in result["itinerary"] if day.date == date(2026, 12, 16))
    assert [activity.name for activity in day.activities] == ["A", "B"]


@pytest.mark.asyncio
async def test_itinerary_notes_keep_unresolved_issue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalid = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[ItineraryActivity(name="NoTime", category="c")],
            )
        ]
    )

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return {"structured_response": invalid}

    async def fake_create() -> Any:
        return FakeAgent()

    async def no_routes(days: Any) -> tuple[Any, list[str]]:
        return days, []

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "_apply_routes", no_routes)

    result = await nodes.itinerary_agent(make_research_state())

    assert any("Unresolved itinerary issue" in note for note in result["notes"])
    # Legitimate missing-flight note is preserved.
    assert any("No flight options were found" in note for note in result["notes"])


def _route_activity(
    name: str,
    *,
    time: str | None = None,
    end_time: str | None = None,
    category: str = "tourism.attraction",
    distance: float | None = None,
    duration: int | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    verified: bool = True,
) -> ItineraryActivity:
    return ItineraryActivity(
        name=name,
        category=category,
        time=time,
        end_time=end_time,
        travel_distance_km=distance,
        travel_duration_minutes=duration,
        latitude=latitude,
        longitude=longitude,
        coordinates_verified=verified,
    )


def test_day_route_coverage_full() -> None:
    day = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[
            _route_activity("A", latitude=51.5, longitude=-0.1),
            _route_activity(
                "B", distance=0.9, duration=12, latitude=51.51, longitude=-0.11
            ),
            _route_activity(
                "C", distance=0.4, duration=8, latitude=51.52, longitude=-0.12
            ),
        ],
    )

    assert nodes._day_route_coverage(day) == (2, 2, [])


def test_day_route_coverage_partial() -> None:
    day = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[
            _route_activity("A", latitude=51.5, longitude=-0.1),
            _route_activity(
                "B", distance=0.9, duration=12, latitude=51.51, longitude=-0.11
            ),
            _route_activity("C", latitude=51.52, longitude=-0.12),
        ],
    )

    routed, expected, missing = nodes._day_route_coverage(day)

    assert (routed, expected) == (1, 2)
    assert missing == ['"C" (from "B": route data unavailable)']


def test_day_route_coverage_none() -> None:
    day = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[
            _route_activity("A", latitude=51.5, longitude=-0.1),
            _route_activity("B", latitude=51.51, longitude=-0.11),
        ],
    )

    assert nodes._day_route_coverage(day) == (
        0,
        1,
        ['"B" (from "A": route data unavailable)'],
    )


def test_day_route_coverage_zero_counts_as_covered() -> None:
    day = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[
            _route_activity("A", latitude=51.5, longitude=-0.1),
            _route_activity(
                "B", distance=0.0, duration=0, latitude=51.5, longitude=-0.1
            ),
        ],
    )

    assert nodes._day_route_coverage(day) == (1, 1, [])


def test_day_route_coverage_distinguishes_missing_coordinates() -> None:
    day = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[
            _route_activity("A", latitude=51.5, longitude=-0.1),
            _route_activity(
                "B", distance=0.9, duration=12, latitude=51.51, longitude=-0.11
            ),
            _route_activity("C"),
        ],
    )

    routed, expected, missing = nodes._day_route_coverage(day)

    assert (routed, expected) == (1, 2)
    assert missing == ['"C" (from "B": missing coordinates)']


def test_day_route_coverage_single_activity_has_no_transitions() -> None:
    day = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[_route_activity("A", latitude=51.5, longitude=-0.1)],
    )

    assert nodes._day_route_coverage(day) == (0, 0, [])


def test_format_plan_renders_route_coverage() -> None:
    plan = TravelPlan(
        request=make_request(),
        itinerary=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    _route_activity("A", latitude=51.5, longitude=-0.1),
                    _route_activity(
                        "B",
                        distance=0.9,
                        duration=12,
                        latitude=51.51,
                        longitude=-0.11,
                    ),
                    _route_activity("C", latitude=51.52, longitude=-0.12),
                ],
            )
        ],
        currency="PLN",
    )

    text = nodes._format_plan(plan)

    assert "Routed 1 of 2 transitions" in text
    assert 'unrouted: "C" (from "B": route data unavailable)' in text
    assert "↳ 12 min · 0.9 km walk" in text


@pytest.mark.asyncio
async def test_route_coverage_reflects_finalized_itinerary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00", end_time="10:00", name="A", category="c"
                    ),
                    ItineraryActivity(
                        time="10:30", end_time="11:00", name="B", category="c"
                    ),
                    ItineraryActivity(name="C", category="c"),
                ],
            )
        ]
    )

    class FakeAgent:
        async def ainvoke(self, _input: Any) -> dict[str, Any]:
            return {"structured_response": response}

    async def fake_create() -> Any:
        return FakeAgent()

    async def no_routes(days: Any) -> tuple[Any, list[str]]:
        return days, []

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "_apply_routes", no_routes)

    result = await nodes.itinerary_agent(make_research_state())
    plan = TravelPlan(
        request=make_request(), itinerary=result["itinerary"], currency="PLN"
    )

    text = nodes._format_plan(plan)

    assert "Routed 0 of 1 transitions" in text
    assert '"C" (from' not in text


@pytest.mark.asyncio
async def test_route_coverage_not_duplicated_across_corrections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    overlapping = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00", end_time="11:00", name="A", category="c"
                    ),
                    ItineraryActivity(
                        time="10:00", end_time="12:00", name="B", category="c"
                    ),
                ],
            )
        ]
    )
    fixed = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00", end_time="10:00", name="A", category="c"
                    ),
                    ItineraryActivity(
                        time="11:00", end_time="12:00", name="B", category="c"
                    ),
                ],
            )
        ]
    )
    sequence = _SequenceFakeAgent([overlapping, fixed])

    async def fake_create() -> Any:
        return sequence

    async def no_routes(days: Any) -> tuple[Any, list[str]]:
        return days, []

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "_apply_routes", no_routes)

    result = await nodes.itinerary_agent(make_research_state())
    plan = TravelPlan(
        request=make_request(), itinerary=result["itinerary"], currency="PLN"
    )

    text = nodes._format_plan(plan)

    assert sequence.calls >= 2
    assert text.count("Routed ") == 1


def test_history_interest_matches_historic_landmarks() -> None:
    terms = nodes._interest_terms(["history"])

    assert nodes._matches_interest(
        _place("Tower of London", "tourism.attraction"), terms
    )
    assert nodes._matches_interest(
        _place("Buckingham Palace", "tourism.attraction"), terms
    )
    assert nodes._matches_interest(
        _place("Heritage Centre", "tourism.attraction"), terms
    )


def test_architecture_interest_matches_architectural_landmarks() -> None:
    terms = nodes._interest_terms(["architecture"])

    assert nodes._matches_interest(
        _place("St Paul's Cathedral", "tourism.attraction"), terms
    )
    assert nodes._matches_interest(_place("Tower Bridge", "tourism.attraction"), terms)


def test_museum_interest_still_matches_museums_and_galleries() -> None:
    terms = nodes._interest_terms(["museums"])

    assert nodes._matches_interest(_place("City Museum", "entertainment.museum"), terms)
    assert nodes._matches_interest(
        _place("National Gallery", "entertainment.museum"), terms
    )


def test_local_food_interest_matches_restaurant_places() -> None:
    terms = nodes._interest_terms(["local food"])

    assert nodes._matches_interest(
        _place("Borough Market", "catering.restaurant"), terms
    )
    assert nodes._matches_interest(_place("The Ivy", "catering.restaurant"), terms)


def test_generic_artwork_does_not_outrank_historic_landmark() -> None:
    places = [
        _place("War Memorial", "tourism.attraction.artwork", rating=5.0),
        _place("Tower of London", "tourism.attraction", rating=3.0),
    ]

    selection = nodes._select_places_detailed(places, ["history"])
    names = [place.name for place in selection.places]

    assert names[0] == "Tower of London"
    assert "War Memorial" in names


def test_museums_do_not_dominate_other_interests() -> None:
    places = [
        _place("City Museum", "entertainment.museum", rating=3.0),
        _place("Tower of London", "tourism.attraction", rating=4.5),
    ]

    selection = nodes._select_places_detailed(places, ["museums", "history"])
    names = [place.name for place in selection.places]

    assert set(names) == {"City Museum", "Tower of London"}
    # A clearly relevant, higher-rated landmark can outrank the museum.
    assert names[0] == "Tower of London"


def test_destination_prompt_includes_balanced_selection_guidance() -> None:
    request = make_request().model_copy(
        update={"interests": ["history", "architecture", "museums", "local food"]}
    )

    prompt = nodes._destination_prompt(request)

    for term in ("history", "architecture", "museums", "local food"):
        assert term in prompt
    assert "balanced selection" in prompt.lower()
    assert "historical and architectural" in prompt.lower()
    assert "reflect local food" in prompt.lower()


def test_destination_prompt_conditions_restaurants_on_food_interest() -> None:
    request = make_request().model_copy(update={"interests": ["history"]})

    prompt = nodes._destination_prompt(request)

    assert "only if they suit the request" in prompt.lower()
    assert "reflect local food" not in prompt.lower()


def test_destination_prompt_uses_single_places_tool_and_target() -> None:
    request = make_request()

    prompt = nodes._destination_prompt(request)

    # One configurable search tool, no removed per-type tools.
    assert "search_places" in prompt
    assert "search_attractions" not in prompt
    assert "search_restaurants" not in prompt
    # The target place count and limit scale with the trip duration.
    target = nodes.target_place_count(len(nodes._trip_dates(request)))
    assert f"limit={target}" in prompt


def test_itinerary_prompt_includes_schedule_guidance() -> None:
    state = create_initial_state(make_request())

    prompt = nodes._itinerary_prompt(state)

    assert "Spread the researched places" in prompt
    assert "duration_minutes" in prompt
    assert "estimated_visit_duration_minutes" in prompt


def test_correction_prompt_asks_to_fix_scheduling_issues() -> None:
    state = create_initial_state(make_request())

    prompt = nodes._correction_prompt(state, [], ["Activity 'A' leaves a gap."])

    assert "underlying issue" in prompt.lower()
    assert "gap" in prompt


def test_place_summary_includes_estimated_visit_duration() -> None:
    summary = nodes._place_summary(_place("Museum", "entertainment.museum"))

    assert "estimated_visit_duration_minutes" in summary


def test_itinerary_prompt_includes_meal_windows() -> None:
    state = create_initial_state(make_request())

    prompt = nodes._itinerary_prompt(state)

    assert "07:00-10:00" in prompt
    assert "12:00-15:00" in prompt
    assert "18:00-21:00" in prompt


def test_correction_prompt_includes_meal_windows() -> None:
    state = create_initial_state(make_request())

    prompt = nodes._correction_prompt(state, [], [])

    assert "meal window" in prompt.lower()
    assert "12:00-15:00" in prompt


@pytest.mark.asyncio
async def test_correction_reschedules_restaurant_preserving_sightseeing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    initial = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00",
                        end_time="10:00",
                        name="Museum",
                        category="tourism.attraction",
                    ),
                    ItineraryActivity(
                        time="16:00",
                        end_time="17:00",
                        name="Late Lunch",
                        category="catering.restaurant",
                        meal_period="lunch",
                    ),
                ],
            )
        ]
    )
    fixed = ItineraryResponse(
        days=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    ItineraryActivity(
                        time="09:00",
                        end_time="10:00",
                        name="Museum",
                        category="tourism.attraction",
                    ),
                    ItineraryActivity(
                        time="13:00",
                        end_time="14:00",
                        name="Late Lunch",
                        category="catering.restaurant",
                        meal_period="lunch",
                    ),
                ],
            )
        ]
    )
    sequence = _SequenceFakeAgent([initial, fixed])

    async def fake_create() -> Any:
        return sequence

    async def no_routes(days: Any) -> tuple[Any, list[str]]:
        return days, []

    monkeypatch.setattr(nodes, "create_itinerary_agent", fake_create)
    monkeypatch.setattr(nodes, "_apply_routes", no_routes)

    result = await nodes.itinerary_agent(make_research_state())

    assert sequence.calls == 2
    day = next(day for day in result["itinerary"] if day.date == date(2026, 12, 16))
    by_name = {activity.name: activity for activity in day.activities}
    assert by_name["Museum"].time == "09:00"
    assert by_name["Late Lunch"].time == "13:00"


def _quality_plan(
    *,
    places: list[Place] | None = None,
    itinerary: list[ItineraryDay] | None = None,
) -> TravelPlan:
    return TravelPlan(
        request=make_request(),
        places=places or [],
        itinerary=itinerary or [],
        currency="PLN",
    )


def test_quality_gate_passes_valid_plan() -> None:
    plan = _quality_plan(
        places=[_place("Museum", "tourism.attraction")],
        itinerary=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    _route_activity(
                        "Museum",
                        time="09:00",
                        end_time="10:00",
                        latitude=51.5,
                        longitude=-0.1,
                    )
                ],
            )
        ],
    )

    quality = nodes._assess_plan_quality(plan)

    assert quality.status == "ok"
    assert quality.warnings == []


def test_quality_gate_reports_unordered_activities() -> None:
    plan = _quality_plan(
        itinerary=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    _route_activity("B", time="11:00", end_time="12:00"),
                    _route_activity("A", time="09:00", end_time="10:00"),
                ],
            )
        ]
    )

    quality = nodes._assess_plan_quality(plan)

    assert any("chronological order" in warning for warning in quality.warnings)


def test_quality_gate_reports_incomplete_route_coverage_once() -> None:
    plan = _quality_plan(
        itinerary=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    _route_activity("A", time="09:00", end_time="10:00"),
                    _route_activity("B", time="11:00", end_time="12:00"),
                ],
            )
        ]
    )

    quality = nodes._assess_plan_quality(plan)
    route_warnings = [w for w in quality.warnings if "route coverage" in w.lower()]

    assert len(route_warnings) == 1


def test_quality_gate_identity_reliable_match_passes() -> None:
    plan = _quality_plan(
        places=[_place("Tower of London", "tourism.attraction")],
        itinerary=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    _route_activity("Tower of London", time="09:00", end_time="10:00")
                ],
            )
        ],
    )

    quality = nodes._assess_plan_quality(plan)

    assert quality.warnings == []


def test_quality_gate_identity_conflict_reported() -> None:
    plan = _quality_plan(
        places=[_place("Tower of London", "tourism.attraction")],
        itinerary=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    _route_activity(
                        "Tower of London",
                        time="09:00",
                        end_time="10:00",
                        category="entertainment.museum",
                    )
                ],
            )
        ],
    )

    quality = nodes._assess_plan_quality(plan)

    assert any("researched place is" in warning for warning in quality.warnings)


def test_quality_gate_identity_ambiguous_no_warning() -> None:
    plan = _quality_plan(
        places=[_place("Tower of London", "tourism.attraction")],
        itinerary=[
            ItineraryDay(
                date=date(2026, 12, 16),
                title="Day",
                activities=[
                    _route_activity(
                        "Unmatched Landmark", time="09:00", end_time="10:00"
                    )
                ],
            )
        ],
    )

    quality = nodes._assess_plan_quality(plan)

    assert quality.warnings == []


def test_quality_gate_flags_empty_usable_day() -> None:
    plan = _quality_plan(
        itinerary=[ItineraryDay(date=date(2026, 12, 16), title="Day", activities=[])]
    )

    quality = nodes._assess_plan_quality(plan)

    assert any(
        "No activities were planned for 2026-12-16" in w for w in quality.warnings
    )


def test_quality_gate_skips_arrival_and_departure_days() -> None:
    plan = _quality_plan(
        itinerary=[
            ItineraryDay(date=date(2026, 12, 15), title="Arrival", activities=[]),
            ItineraryDay(date=date(2026, 12, 17), title="Departure", activities=[]),
        ]
    )

    quality = nodes._assess_plan_quality(plan)

    assert quality.warnings == []


def test_quality_gate_does_not_modify_activities() -> None:
    itinerary = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[
                _route_activity("A", time="09:00", end_time="10:00"),
                _route_activity("B", time="11:00", end_time="12:00"),
            ],
        )
    ]
    state = create_initial_state(make_request())
    state["itinerary"] = itinerary

    plan = nodes.build_travel_plan(state)

    assert plan.itinerary == itinerary


def test_build_travel_plan_dedupes_notes_and_preserves_missing_data() -> None:
    state = create_initial_state(make_request())
    state["notes"] = ["A", "A", "B"]

    plan = nodes.build_travel_plan(state)

    assert plan.notes.count("A") == 1
    assert plan.notes.count("B") == 1
    assert any(
        "No attractions or restaurants are available" in note for note in plan.notes
    )


def test_build_travel_plan_runs_quality_assessment_on_final_plan() -> None:
    state = create_initial_state(make_request())
    state["itinerary"] = [
        ItineraryDay(date=date(2026, 12, 16), title="Day", activities=[])
    ]

    plan = nodes.build_travel_plan(state)

    assert any("No activities were planned for 2026-12-16" in n for n in plan.notes)


@pytest.mark.asyncio
async def test_apply_routes_skips_unverified_coordinates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    day = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[
            _route_activity("A", latitude=51.5, longitude=-0.1, verified=False),
            _route_activity("B", latitude=51.6, longitude=-0.2, verified=False),
        ],
    )
    calls: list[Any] = []

    async def fake_fetch(
        client: Any, coordinates: list[tuple[float, float]]
    ) -> tuple[list[list[float]], list[list[float]]]:
        calls.append(coordinates)
        size = len(coordinates)
        return (
            [[0.0 if i == j else 1000.0 for j in range(size)] for i in range(size)],
            [[0.0 if i == j else 600.0 for j in range(size)] for i in range(size)],
        )

    monkeypatch.setattr(nodes, "_fetch_matrix", fake_fetch)

    updated, notes = await nodes._apply_routes([day])

    assert calls == []
    assert updated[0].activities[1].travel_distance_km is None
    assert any("unverified" in note for note in notes)


def test_day_route_coverage_reports_unverified_coordinates() -> None:
    day = ItineraryDay(
        date=date(2026, 12, 16),
        title="Day",
        activities=[
            _route_activity("A", latitude=51.5, longitude=-0.1, verified=False),
            _route_activity("B", latitude=51.6, longitude=-0.2, verified=False),
        ],
    )

    routed, expected, missing = nodes._day_route_coverage(day)

    assert (routed, expected) == (0, 1)
    assert missing == ['"B" (from "A": unverified coordinates)']


def test_route_observability_note_mentions_verified_counts() -> None:
    note = nodes._route_observability_note(2, 2, 2, 1, 1)

    assert "2 with coordinates (2 verified)" in note
    assert "1 route(s) calculated" in note


def test_build_travel_plan_drops_false_no_travel_claim() -> None:
    state = create_initial_state(make_request())
    state["notes"] = ["No travel durations or distances have been calculated."]
    state["itinerary"] = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[
                _route_activity("A", time="09:00", end_time="10:00"),
                _route_activity(
                    "B",
                    time="10:30",
                    end_time="11:00",
                    distance=0.9,
                    duration=12,
                ),
            ],
        )
    ]

    plan = nodes.build_travel_plan(state)

    assert not any("have been calculated" in note for note in plan.notes)


def test_build_travel_plan_keeps_no_travel_claim_without_routes() -> None:
    state = create_initial_state(make_request())
    state["notes"] = ["No travel durations or distances have been calculated."]
    state["itinerary"] = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[_route_activity("A", time="09:00", end_time="10:00")],
        )
    ]

    plan = nodes.build_travel_plan(state)

    assert any("have been calculated" in note for note in plan.notes)


def test_build_travel_plan_keeps_route_calculation_note() -> None:
    state = create_initial_state(make_request())
    state["notes"] = ["Route calculation: 1 route(s) calculated."]
    state["itinerary"] = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day",
            activities=[
                _route_activity("A", time="09:00", end_time="10:00"),
                _route_activity(
                    "B", time="10:30", end_time="11:00", distance=0.9, duration=12
                ),
            ],
        )
    ]

    plan = nodes.build_travel_plan(state)

    assert any("Route calculation" in note for note in plan.notes)


def test_build_travel_plan_collapses_missing_flight_notes() -> None:
    state = create_initial_state(make_request())
    state["notes"] = ["No flights were found for the requested route and dates."]

    plan = nodes.build_travel_plan(state)

    flight_notes = [note for note in plan.notes if "no flight" in note.lower()]
    assert len(flight_notes) == 1
    assert "requested route and dates" in flight_notes[0]


def test_build_travel_plan_keeps_distinct_missing_notes() -> None:
    state = create_initial_state(make_request())

    plan = nodes.build_travel_plan(state)

    notes = plan.notes
    assert any("No flight options are available" in note for note in notes)
    assert any("No hotel options are available" in note for note in notes)
    assert any("No attractions or restaurants are available" in note for note in notes)


def test_mcp_server_params_use_no_sync() -> None:
    for params in (
        nodes._geography_server_params(),
        nodes._notification_server_params(),
    ):
        assert params.command == "uv"
        assert "--project" in params.args
        assert "--no-sync" in params.args


@pytest.mark.asyncio
async def test_weather_unavailable_still_plans_and_notifies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = install_agents(monkeypatch)

    async def no_weather_destination() -> Any:
        return FakeAgent(destination_response(), messages=[])

    monkeypatch.setattr(nodes, "create_destination_agent", no_weather_destination)

    result = await invoke()

    assert result["weather"] is None
    assert result["final_plan"] is not None
    assert result["status"] == "completed"
    assert any(
        "Weather forecast is not available yet" in note for note in result["notes"]
    )
    assert "notify" in calls


@pytest.mark.asyncio
async def test_destination_weather_failure_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    messages = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "get_weather_forecast",
                    "args": {},
                    "id": "w1",
                    "type": "tool_call",
                }
            ],
        ),
        ToolMessage(
            content="provider down",
            tool_call_id="w1",
            name="get_weather_forecast",
            status="error",
        ),
    ]

    async def failing_weather_destination() -> Any:
        return FakeAgent(destination_response(), messages=messages)

    monkeypatch.setattr(nodes, "create_destination_agent", failing_weather_destination)

    result = await nodes.destination_agent(create_initial_state(make_request()))

    assert result["weather"] is None
    assert any("could not be retrieved" in note for note in result["notes"])


def _flight_option(**overrides: Any) -> FlightOption:
    base: dict[str, Any] = {
        "airline": "LOT",
        "flight_number": "LO123",
        "departure_airport": "WAW",
        "arrival_airport": "LHR",
        "departure_at": datetime(2026, 12, 15, 8, 0),
        "arrival_at": datetime(2026, 12, 15, 11, 0),
        "duration_minutes": 180,
        "stops": 0,
        "price": Decimal("500"),
        "currency": "PLN",
    }
    base.update(overrides)
    return FlightOption(**base)


def test_format_plan_labels_outbound_and_return() -> None:
    option = _flight_option(
        return_airline="LOT",
        return_flight_number="LO124",
        return_departure_airport="LHR",
        return_arrival_airport="WAW",
        return_departure_at=datetime(2026, 12, 17, 17, 0),
        return_arrival_at=datetime(2026, 12, 17, 20, 0),
        return_duration_minutes=180,
        return_stops=0,
    )
    plan = TravelPlan(request=make_request(), flight_options=[option], currency="PLN")

    text = nodes._format_plan(plan)

    assert (
        "- Outbound: LOT LO123 WAW -> LHR 2026-12-15 08:00 -> "
        "2026-12-15 11:00 (500 PLN, direct)" in text
    )
    assert (
        "  Return: LOT LO124 LHR -> WAW 2026-12-17 17:00 -> "
        "2026-12-17 20:00 (180 min, direct)" in text
    )
    # The itinerary price is shown once, not per segment.
    assert text.count("500 PLN") == 1


def test_format_plan_reports_connecting_and_missing_return() -> None:
    option = _flight_option(stops=1)
    plan = TravelPlan(request=make_request(), flight_options=[option], currency="PLN")

    text = nodes._format_plan(plan)

    assert "1 stop(s)" in text
    assert "Return flight details are unavailable." in text


def test_format_plan_omits_flights_when_none() -> None:
    plan = TravelPlan(request=make_request(), currency="PLN")

    assert "Flights:" not in nodes._format_plan(plan)


def _cost_hotel(
    currency: str, price_total: Decimal | None = Decimal("800")
) -> HotelOption:
    return HotelOption(
        name="Hotel",
        currency=currency,
        check_in_date=date(2026, 12, 15),
        check_out_date=date(2026, 12, 17),
        price_total=price_total,
    )


def test_total_cost_uses_matching_currency() -> None:
    state = create_initial_state(make_request())
    flight = _flight_option()
    hotel = _cost_hotel("PLN")
    state["flight_options"] = [flight]
    state["hotel_options"] = [hotel]
    state["selected_flight"] = flight
    state["selected_hotel"] = hotel

    plan = nodes.build_travel_plan(state)

    assert plan.estimated_total_cost == Decimal("1300")


def test_total_cost_unavailable_when_currencies_differ() -> None:
    state = create_initial_state(make_request())
    state["flight_options"] = [_flight_option()]
    state["hotel_options"] = [_cost_hotel("USD")]
    state["selected_flight"] = _flight_option()
    state["selected_hotel"] = _cost_hotel("USD")

    plan = nodes.build_travel_plan(state)

    assert plan.estimated_total_cost is None
    assert any("not all in the requested currency" in note for note in plan.notes)
    assert "Estimated total cost:" not in nodes._format_plan(plan)


def test_total_cost_unavailable_without_hotels() -> None:
    state = create_initial_state(make_request())
    state["flight_options"] = [_flight_option()]

    plan = nodes.build_travel_plan(state)

    assert plan.estimated_total_cost is None
    assert any(
        "requires at least one flight and one hotel" in note for note in plan.notes
    )


def test_total_cost_unavailable_with_mixed_hotel_currencies() -> None:
    state = create_initial_state(make_request())
    state["flight_options"] = [_flight_option()]
    state["hotel_options"] = [_cost_hotel("PLN"), _cost_hotel("EUR")]

    plan = nodes.build_travel_plan(state)

    assert plan.estimated_total_cost is None
    assert any("not all in the requested currency" in note for note in plan.notes)


def test_cost_breakdown_matches_total_and_marks_selected_hotel() -> None:
    state = create_initial_state(make_request())
    flight = _flight_option()
    hotel = _cost_hotel("PLN", Decimal("800"))
    other = _cost_hotel("PLN", Decimal("100")).model_copy(
        update={"name": "Other Hotel"}
    )
    state["flight_options"] = [flight]
    state["hotel_options"] = [hotel, other]
    state["selected_flight"] = flight
    state["selected_hotel"] = hotel

    text = nodes._format_plan(nodes.build_travel_plan(state))

    assert "Estimated total cost: 1300 PLN" in text
    assert "Cost breakdown:" in text
    assert "- Round-trip flights (1 adult): 500 PLN" in text
    assert "- Hotel: Hotel — 800 PLN (2 nights)" in text
    assert "- Total: 1300 PLN" in text
    # Every hotel is kept, but only the cost-estimate hotel is marked.
    assert "- Other Hotel (100 PLN)" in text
    assert text.count("[Selected for cost estimate]") == 1
    assert "- Hotel (800 PLN)  [Selected for cost estimate]" in text
    # Selected-hotel stay details come from the trip dates.
    assert "Selected hotel: Hotel" in text
    assert "Check-in: 2026-12-15" in text
    assert "Check-out: 2026-12-17" in text
    assert "Duration: 2 nights" in text
    assert "Price: 800 PLN" in text


def test_cost_breakdown_unavailable_without_flight() -> None:
    state = create_initial_state(make_request())
    hotel = _cost_hotel("PLN", Decimal("800"))
    state["hotel_options"] = [hotel]
    state["selected_hotel"] = hotel

    text = nodes._format_plan(nodes.build_travel_plan(state))

    assert "Estimated total cost:" not in text
    assert "- Round-trip flights (1 adult): unavailable" in text
    assert "- Total: unavailable" in text
    assert "Price: 800 PLN" in text


def test_cost_breakdown_withholds_total_on_currency_mismatch() -> None:
    state = create_initial_state(make_request())
    flight = _flight_option()
    hotel = _cost_hotel("USD", Decimal("800"))
    state["flight_options"] = [flight]
    state["hotel_options"] = [hotel]
    state["selected_flight"] = flight
    state["selected_hotel"] = hotel

    text = nodes._format_plan(nodes.build_travel_plan(state))

    assert "Estimated total cost:" not in text
    assert "- Hotel: Hotel — unavailable (currency mismatch)" in text
    assert "- Total: unavailable" in text


def test_cost_breakdown_hotel_without_price() -> None:
    state = create_initial_state(make_request())
    flight = _flight_option()
    hotel = _cost_hotel("PLN", None)
    state["flight_options"] = [flight]
    state["hotel_options"] = [hotel]
    state["selected_flight"] = flight
    state["selected_hotel"] = hotel

    text = nodes._format_plan(nodes.build_travel_plan(state))

    assert "- Hotel: Hotel — price unavailable (2 nights)" in text
    assert "- Total: unavailable" in text


def _flight_tool_messages(
    airline: str = "PARSED", *, with_return: bool = True
) -> list[Any]:
    option: dict[str, Any] = {
        "flights": [
            {
                "departure_airport": {"id": "WAW", "time": "2026-12-15 08:00"},
                "arrival_airport": {"id": "LHR", "time": "2026-12-15 11:00"},
                "airline": airline,
                "flight_number": "LO 1",
                "duration": 180,
            }
        ],
        "total_duration": 180,
        "price": 500,
    }
    if with_return:
        option["return_option"] = {
            "flights": [
                {
                    "departure_airport": {"id": "LHR", "time": "2026-12-17 17:00"},
                    "arrival_airport": {"id": "WAW", "time": "2026-12-17 20:00"},
                    "airline": airline,
                    "flight_number": "LO 2",
                    "duration": 180,
                }
            ]
        }
    payload = {
        "best_flights": [option],
        "other_flights": [],
        "return_status": "available" if with_return else "missing_token",
        "requested_currency": "PLN",
        "confirmed_currency": "PLN",
    }
    return [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "travel-search_search_flights",
                    "args": {},
                    "id": "f1",
                    "type": "tool_call",
                }
            ],
        ),
        ToolMessage(
            content=[{"type": "text", "text": json.dumps(payload)}],
            tool_call_id="f1",
            name="travel-search_search_flights",
        ),
    ]


@pytest.mark.asyncio
async def test_transport_node_uses_parsed_flights(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llm_flight = (
        transport_response().flight_options[0].model_copy(update={"airline": "LLM"})
    )

    async def fake_transport_agent(currency: str | None = None) -> Any:
        return FakeAgent(
            TransportResponse(flight_options=[llm_flight]),
            messages=_flight_tool_messages("PARSED"),
        )

    monkeypatch.setattr(nodes, "create_transport_agent", fake_transport_agent)

    result = await nodes.transport_agent(create_initial_state(make_request()))

    assert [flight.airline for flight in result["flight_options"]] == ["PARSED"]
    assert result["flight_options"][0].has_return is True


@pytest.mark.asyncio
async def test_transport_node_does_not_fall_back_on_malformed_flights(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_transport_agent(currency: str | None = None) -> Any:
        return FakeAgent(
            TransportResponse(flight_options=transport_response().flight_options),
            messages=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "travel-search_search_flights",
                            "args": {},
                            "id": "f1",
                            "type": "tool_call",
                        }
                    ],
                ),
                ToolMessage(
                    content=[
                        {"type": "text", "text": json.dumps({"best_flights": "x"})}
                    ],
                    tool_call_id="f1",
                    name="travel-search_search_flights",
                ),
            ],
        )

    monkeypatch.setattr(nodes, "create_transport_agent", fake_transport_agent)

    result = await nodes.transport_agent(create_initial_state(make_request()))

    assert result["flight_options"] == []


def test_finalize_plan_success_sets_completed_status() -> None:
    state = create_initial_state(make_request())
    state["weather"] = destination_response().weather

    result = nodes.finalize_plan(state)

    assert result["status"] == "completed"
    assert result["final_plan"] is not None


def test_finalize_plan_unusable_state_fails() -> None:
    state = create_initial_state(make_request())

    result = nodes.finalize_plan(state)

    assert result["status"] == "failed"
    assert result["final_plan"] is None
    assert result["errors"] == ["The workflow could not produce a usable travel plan."]


def test_itinerary_prompt_includes_return_flight_details() -> None:
    state = create_initial_state(make_request())
    state["flight_options"] = [
        _flight_option(
            return_airline="LOT",
            return_flight_number="LO124",
            return_departure_airport="LHR",
            return_arrival_airport="WAW",
            return_departure_at=datetime(2026, 12, 17, 18, 0),
            return_arrival_at=datetime(2026, 12, 17, 21, 0),
        )
    ]

    prompt = nodes._itinerary_prompt(state)

    assert '"return_departure_at": "2026-12-17T18:00:00"' in prompt
    assert '"return_airline": "LOT"' in prompt
    assert '"return_departure_airport": "LHR"' in prompt
    assert '"return_arrival_airport": "WAW"' in prompt
    assert "return departure time is known" in prompt
    assert "do not leave the whole return day empty" in prompt


def test_itinerary_prompt_handles_missing_return_fields() -> None:
    state = create_initial_state(make_request())
    state["flight_options"] = [_flight_option()]

    prompt = nodes._itinerary_prompt(state)

    assert "departure_at" in prompt
    assert "return_departure_at" not in prompt
    assert "return_airline" not in prompt
