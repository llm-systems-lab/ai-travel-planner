"""Tests for OpenRouter-based transport selection and its deterministic fallback."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from travel_agent.agents.selection import SYSTEM_PROMPT, SelectionChoice
from travel_agent.graph import nodes
from travel_agent.schemas import FlightOption, HotelOption, TravelRequest
from travel_agent.selection import (
    MAX_CANDIDATES,
    TransportCandidate,
    build_candidates,
    select_candidate,
)

CHECK_IN = date(2026, 12, 15)
CHECK_OUT = date(2026, 12, 18)


def make_request(
    *, currency: str = "EUR", total_budget: float | None = None
) -> TravelRequest:
    return TravelRequest(
        origin="Warsaw, Poland",
        destination="London, United Kingdom",
        departure_date=CHECK_IN,
        return_date=CHECK_OUT,
        adults=1,
        currency=currency,
        total_budget=total_budget,
    )


def make_flight(
    *,
    number: str = "LO 1",
    price: str = "100",
    currency: str = "EUR",
    stops: int = 0,
    duration: int = 120,
    round_trip: bool = False,
) -> FlightOption:
    return_fields = (
        {
            "return_airline": "LOT",
            "return_flight_number": "LO 2",
            "return_departure_airport": "LHR",
            "return_arrival_airport": "WAW",
            "return_departure_at": datetime(2026, 12, 18, 18, 0),
            "return_arrival_at": datetime(2026, 12, 18, 21, 0),
        }
        if round_trip
        else {}
    )
    return FlightOption(
        airline="LOT",
        flight_number=number,
        departure_airport="WAW",
        arrival_airport="LHR",
        departure_at=datetime(2026, 12, 15, 8, 0),
        arrival_at=datetime(2026, 12, 15, 10, 0),
        duration_minutes=duration,
        stops=stops,
        price=Decimal(price),
        currency=currency,
        **return_fields,
    )


def make_hotel(
    *,
    name: str,
    price_total: str | None = None,
    currency: str = "EUR",
    rating: float | None = None,
    hotel_class: int | None = None,
    review_count: int | None = None,
) -> HotelOption:
    return HotelOption(
        name=name,
        price_total=None if price_total is None else Decimal(price_total),
        currency=currency,
        rating=rating,
        hotel_class=hotel_class,
        review_count=review_count,
        check_in_date=CHECK_IN,
        check_out_date=CHECK_OUT,
    )


class _FakeAgent:
    def __init__(self, *, response: object = None, error: Exception | None = None):
        self.response = response
        self.error = error
        self.calls = 0

    async def ainvoke(self, _payload: object) -> object:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return {"structured_response": self.response}


def _patch_selection(
    monkeypatch: pytest.MonkeyPatch, agent: _FakeAgent
) -> dict[str, int]:
    calls = {"factories": 0}

    async def factory() -> _FakeAgent:
        calls["factories"] += 1
        return agent

    monkeypatch.setattr(nodes, "create_selection_agent", factory)
    return calls


def _state(
    *, budget: float | None, flight: FlightOption, hotels: list[HotelOption]
) -> dict[str, object]:
    return {
        "request": make_request(total_budget=budget),
        "flight_options": [flight],
        "hotel_options": hotels,
        "places": [],
        "weather": None,
    }


def _two_hotels() -> tuple[HotelOption, HotelOption]:
    high = make_hotel(
        name="High", price_total="500", rating=4.8, hotel_class=5, review_count=1500
    )
    low = make_hotel(
        name="Low", price_total="60", rating=2.0, hotel_class=2, review_count=50
    )
    return high, low


@pytest.mark.asyncio
async def test_valid_selection_overrides_deterministic_pick(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flight = make_flight(price="100")
    high, low = _two_hotels()
    agent = _FakeAgent(
        response=SelectionChoice(combination_id="c1", explanation="Best value.")
    )
    _patch_selection(monkeypatch, agent)

    update = await nodes.rank_hotels(
        _state(budget=900.0, flight=flight, hotels=[high, low])
    )

    # The deterministic fallback would pick "High"; the model chose the second
    # candidate ("Low"), and that choice wins.
    assert update["selected_hotel"] is low
    assert update["hotel_options"][0] is low
    assert any("Best value." in note for note in update["notes"])


@pytest.mark.asyncio
async def test_invalid_id_falls_back_to_deterministic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flight = make_flight(price="100")
    high, low = _two_hotels()
    agent = _FakeAgent(
        response=SelectionChoice(combination_id="c99", explanation="Unknown.")
    )
    _patch_selection(monkeypatch, agent)

    update = await nodes.rank_hotels(
        _state(budget=900.0, flight=flight, hotels=[high, low])
    )

    assert update["selected_hotel"] is high


@pytest.mark.asyncio
async def test_unstructured_response_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flight = make_flight(price="100")
    high, low = _two_hotels()
    _patch_selection(monkeypatch, _FakeAgent(response=None))

    update = await nodes.rank_hotels(
        _state(budget=900.0, flight=flight, hotels=[high, low])
    )

    assert update["selected_hotel"] is high


@pytest.mark.asyncio
async def test_model_failure_falls_back_without_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flight = make_flight(price="100")
    high, low = _two_hotels()
    agent = _FakeAgent(error=RuntimeError("429 RESOURCE_EXHAUSTED"))
    calls = _patch_selection(monkeypatch, agent)

    update = await nodes.rank_hotels(
        _state(budget=900.0, flight=flight, hotels=[high, low])
    )

    assert update["selected_hotel"] is high
    assert agent.calls == 1  # no retry on rate limits
    assert calls["factories"] == 1


@pytest.mark.asyncio
async def test_model_skipped_when_fewer_than_two_candidates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flight = make_flight(price="100")
    hotel = make_hotel(name="Only", price_total="500", rating=4.5)
    agent = _FakeAgent(
        response=SelectionChoice(combination_id="c0", explanation="Only one.")
    )
    calls = _patch_selection(monkeypatch, agent)

    update = await nodes.rank_hotels(
        _state(budget=900.0, flight=flight, hotels=[hotel])
    )

    assert calls["factories"] == 0
    assert agent.calls == 0
    assert update["selected_hotel"] is hotel


@pytest.mark.asyncio
async def test_mixed_currency_falls_back_without_calling_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flight = make_flight(price="100", currency="EUR")
    usd = make_hotel(name="USD Hotel", price_total="200", currency="USD")
    agent = _FakeAgent(
        response=SelectionChoice(combination_id="c0", explanation="Ignore.")
    )
    calls = _patch_selection(monkeypatch, agent)

    update = await nodes.rank_hotels(_state(budget=1000.0, flight=flight, hotels=[usd]))

    assert calls["factories"] == 0
    assert update.get("selected_hotel") is None
    assert any("could not be enforced" in note for note in update["notes"])


@pytest.mark.asyncio
async def test_model_skipped_when_nothing_fits_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flight = make_flight(price="400")
    hotel = make_hotel(name="Grand", price_total="800", rating=5.0)
    agent = _FakeAgent(
        response=SelectionChoice(combination_id="c0", explanation="Ignored.")
    )
    calls = _patch_selection(monkeypatch, agent)

    update = await nodes.rank_hotels(
        _state(budget=300.0, flight=flight, hotels=[hotel])
    )

    assert calls["factories"] == 0
    assert update["selected_hotel"] is hotel
    assert any("budget" in note.lower() for note in update["notes"])


def test_build_candidates_includes_over_budget_pairs() -> None:
    flight = make_flight(price="300")
    cheap = make_hotel(name="Cheap", price_total="100")
    pricey = make_hotel(name="Pricey", price_total="900")

    candidates = build_candidates(
        [flight], [cheap, pricey], make_request(total_budget=500.0)
    )

    # Over-budget combinations are offered (within-budget first) rather than
    # excluded, each flagged with its own budget status.
    assert [candidate.hotel.name for candidate in candidates] == ["Cheap", "Pricey"]
    assert candidates[0].total == Decimal("400")
    assert candidates[0].within_budget is True
    assert candidates[1].total == Decimal("1200")
    assert candidates[1].within_budget is False


def test_build_candidates_ids_and_cap() -> None:
    flights = [
        make_flight(number=f"F{index}", duration=120 + index) for index in range(5)
    ]
    hotels = [
        make_hotel(name=f"H{index}", price_total=str(100 + index)) for index in range(5)
    ]

    candidates = build_candidates(flights, hotels, make_request())

    assert len(candidates) == MAX_CANDIDATES
    assert [candidate.id for candidate in candidates] == [
        f"c{index}" for index in range(len(candidates))
    ]
    assert all(candidate.total is not None for candidate in candidates)


def test_build_candidates_mixed_currency_is_incomparable() -> None:
    flight = make_flight(price="100", currency="EUR")
    usd = make_hotel(name="USD", price_total="200", currency="USD")

    # Without a comparable total, the pair is still offered with a null total so
    # quality can decide; no budget filtering discards it.
    budgeted = build_candidates([flight], [usd], make_request(total_budget=1000.0))
    assert len(budgeted) == 1
    assert budgeted[0].total is None
    assert budgeted[0].within_budget is None

    offered = build_candidates([flight], [usd], make_request())
    assert len(offered) == 1
    assert offered[0].total is None
    assert offered[0].within_budget is None


def test_select_candidate_accepts_over_budget_and_rejects_unknown_ids() -> None:
    over = TransportCandidate(
        id="c0",
        flight=make_flight(price="400"),
        hotel=make_hotel(name="H", price_total="400"),
        total=Decimal("800"),
        currency="EUR",
        within_budget=False,
    )
    request = make_request(total_budget=500.0)

    # The budget no longer blocks a selection: the over-budget candidate is valid.
    assert select_candidate([over], "c0", request) is over
    assert select_candidate([over], "cX", request) is None

    within = TransportCandidate(
        id="c1",
        flight=make_flight(),
        hotel=make_hotel(name="H2", price_total="100"),
        total=Decimal("200"),
        currency="EUR",
        within_budget=True,
    )
    assert select_candidate([within], "c1", make_request(total_budget=500.0)) is within


@pytest.mark.asyncio
async def test_model_may_choose_an_over_budget_hotel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Budget 300, flight 100: both hotel combinations exceed the budget, but the
    # budget must not block them from being offered or chosen.
    flight = make_flight(price="100")
    cheaper = make_hotel(
        name="Cheaper", price_total="400", rating=5.0, hotel_class=5, review_count=2000
    )
    pricier = make_hotel(
        name="Pricier", price_total="500", rating=4.0, hotel_class=4, review_count=1000
    )
    agent = _FakeAgent(
        response=SelectionChoice(combination_id="c1", explanation="Worth it.")
    )
    calls = _patch_selection(monkeypatch, agent)

    update = await nodes.rank_hotels(
        _state(budget=300.0, flight=flight, hotels=[cheaper, pricier])
    )

    assert calls["factories"] == 1
    assert update["selected_hotel"] is pricier
    assert update["hotel_options"][0] is pricier


@pytest.mark.asyncio
async def test_override_reports_overrun_without_stale_cheapest_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flight = make_flight(price="100")
    cheaper = make_hotel(
        name="Cheaper", price_total="400", rating=5.0, hotel_class=5, review_count=2000
    )
    pricier = make_hotel(
        name="Pricier", price_total="500", rating=4.0, hotel_class=4, review_count=1000
    )
    agent = _FakeAgent(
        response=SelectionChoice(combination_id="c1", explanation="Worth it.")
    )
    _patch_selection(monkeypatch, agent)

    update = await nodes.rank_hotels(
        _state(budget=300.0, flight=flight, hotels=[cheaper, pricier])
    )

    notes = update["notes"]
    assert update["selected_hotel"] is pricier
    # The deterministic notes must not claim the cheapest option was chosen...
    assert not any("cheapest" in note.lower() for note in notes)
    # ...and the actual overrun for the selected options is reported.
    assert any("over the requested budget" in note for note in notes)


def test_candidate_payload_includes_budget_status() -> None:
    over = TransportCandidate(
        id="c1",
        flight=make_flight(price="300"),
        hotel=make_hotel(name="Pricey", price_total="900"),
        total=Decimal("1200"),
        currency="EUR",
        within_budget=False,
    )
    within = TransportCandidate(
        id="c0",
        flight=make_flight(price="300"),
        hotel=make_hotel(name="Cheap", price_total="100"),
        total=Decimal("400"),
        currency="EUR",
        within_budget=True,
    )

    assert nodes._candidate_payload(over)["within_budget"] is False
    assert nodes._candidate_payload(within)["within_budget"] is True
    assert nodes._candidate_payload(over)["total_price"] == "1200"
    assert nodes._candidate_payload(over)["currency"] == "EUR"


def test_selection_prompt_treats_budget_as_preference() -> None:
    prompt = SYSTEM_PROMPT.lower()

    assert "hard ceiling" not in prompt
    assert "preference" in prompt


@pytest.mark.asyncio
async def test_remaining_budget_note_uses_final_selected_flight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two round-trip flights. The deterministic pick is the cheaper "LOW", but
    # the model overrides to "HIGH"; the remaining-budget note must reference the
    # flight that is actually selected.
    high = make_flight(
        number="HIGH", price="200", stops=0, duration=120, round_trip=True
    )
    low = make_flight(number="LOW", price="150", stops=2, duration=400, round_trip=True)
    hotel = make_hotel(name="Only", price_total="400")
    agent = _FakeAgent(
        response=SelectionChoice(combination_id="c0", explanation="Faster.")
    )
    _patch_selection(monkeypatch, agent)
    state = {
        "request": make_request(total_budget=250.0),
        "flight_options": [high, low],
        "hotel_options": [hotel],
        "places": [],
        "weather": None,
    }

    update = await nodes.rank_hotels(state)

    notes = update["notes"]
    assert update["selected_flight"] is high
    assert any("after the selected flight (200 EUR)" in note for note in notes)
    assert not any("(150 EUR)" in note for note in notes)
