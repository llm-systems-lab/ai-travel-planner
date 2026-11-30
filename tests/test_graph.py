"""Tests for the Travel Planner orchestration graph (all agents mocked)."""

import asyncio
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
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
    TravelPlan,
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
    """A stand-in for Gemini's 429 RESOURCE_EXHAUSTED error."""

    def __init__(self) -> None:
        super().__init__("429 RESOURCE_EXHAUSTED. Please retry in 0s.")
        self.code = 429


class FakeAgent:
    def __init__(self, response: Any, *, invoke_error: Exception | None = None) -> None:
        self._response = response
        self._invoke_error = invoke_error

    async def ainvoke(self, _input: Any) -> dict[str, Any]:
        if self._invoke_error is not None:
            raise self._invoke_error
        return {"structured_response": self._response}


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

    def factory(name: str, outcome: Any, response: Any, hook: Any, invoke_error: Any):
        async def _factory() -> Any:
            recorded.append(name)
            if hook is not None:
                await hook()
            if isinstance(outcome, Exception):
                raise outcome
            return FakeAgent(response, invoke_error=invoke_error)

        return _factory

    monkeypatch.setattr(
        nodes,
        "create_transport_agent",
        factory("transport", transport, transport_response(), on_transport, None),
    )
    monkeypatch.setattr(
        nodes,
        "create_destination_agent",
        factory(
            "destination", destination, destination_response(), on_destination, None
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

    assert prompt.count('"name": "Place ') == nodes.MAX_PLACES_IN_PROMPT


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


def test_rank_hotels_node_limits_and_orders() -> None:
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
        for index in range(8)
    ]

    result = nodes.rank_hotels(state)

    assert len(result["hotel_options"]) == 5


def test_rank_hotels_node_without_hotels_returns_empty_update() -> None:
    assert nodes.rank_hotels(create_initial_state(make_request())) == {}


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
            ItineraryActivity(name="A", category="c", latitude=51.5, longitude=-0.1),
            ItineraryActivity(name="B", category="c", latitude=51.6, longitude=-0.2),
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
            ItineraryActivity(name="A", category="c", latitude=51.5, longitude=-0.1),
            ItineraryActivity(name="B", category="c", latitude=51.6, longitude=-0.2),
            ItineraryActivity(name="C", category="c", latitude=51.7, longitude=-0.3),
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


def test_select_places_deprioritises_generic_artwork() -> None:
    places = [
        _place("Random Sculpture", "tourism.attraction.artwork", rating=5.0),
        _place("Local Museum", "tourism.attraction", rating=3.0),
        _place("Nice Park", "leisure.park", rating=3.0),
    ]

    selected = nodes._select_places(places, [])

    assert selected[-1].name == "Random Sculpture"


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


def test_backfill_preserves_existing_coordinates() -> None:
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
        ),
        Place(
            name="British Museum",
            category="tourism.attraction",
            latitude=51.5194,
            longitude=-0.1270,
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
