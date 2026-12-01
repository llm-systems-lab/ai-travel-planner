"""Tests for deterministic combined flight + hotel budget selection."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from travel_agent.flights import flight_quality_scores
from travel_agent.graph import nodes
from travel_agent.schemas import FlightOption, HotelOption, TravelRequest
from travel_agent.selection import select_transport_options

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


def test_within_budget_prefers_quality_over_cheapest() -> None:
    flight = make_flight(price="100")
    cheap = make_hotel(
        name="Hostel", price_total="60", rating=2.0, hotel_class=2, review_count=50
    )
    nice = make_hotel(
        name="Grand Hotel",
        price_total="500",
        rating=4.8,
        hotel_class=5,
        review_count=1500,
    )

    selection = select_transport_options(
        [flight], [cheap, nice], make_request(total_budget=900.0)
    )

    assert selection.selected_hotel is nice
    assert selection.hotels[0] is nice
    assert selection.selected_flight is flight
    assert selection.notes == []


def test_never_selects_a_combination_over_budget() -> None:
    flight = make_flight(price="300")
    cheap = make_hotel(
        name="Budget Inn",
        price_total="100",
        rating=3.0,
        hotel_class=3,
        review_count=300,
    )
    pricey = make_hotel(
        name="Luxury",
        price_total="900",
        rating=5.0,
        hotel_class=5,
        review_count=2000,
    )

    selection = select_transport_options(
        [flight], [cheap, pricey], make_request(total_budget=500.0)
    )

    assert selection.selected_hotel is cheap
    assert selection.selected_flight is flight
    assert selection.notes == []


def test_cheapest_fallback_and_note_when_nothing_fits() -> None:
    flight = make_flight(price="400")
    cheap = make_hotel(
        name="Hostel", price_total="200", rating=2.0, hotel_class=2, review_count=10
    )
    pricey = make_hotel(
        name="Grand",
        price_total="800",
        rating=5.0,
        hotel_class=5,
        review_count=2000,
    )

    selection = select_transport_options(
        [flight], [cheap, pricey], make_request(total_budget=300.0)
    )

    assert selection.selected_hotel is cheap
    assert selection.selected_flight is flight
    assert len(selection.notes) == 1
    assert "budget" in selection.notes[0].lower()


def test_mixed_currency_prices_are_not_compared_or_added() -> None:
    flight = make_flight(price="100", currency="EUR")
    usd_hotel = make_hotel(name="USD Hotel", price_total="200", currency="USD")

    selection = select_transport_options(
        [flight], [usd_hotel], make_request(total_budget=1000.0)
    )

    assert selection.selected_flight is None
    assert selection.selected_hotel is None
    assert len(selection.notes) == 1
    assert "could not be enforced" in selection.notes[0]


def test_missing_hotel_price_is_not_comparable() -> None:
    flight = make_flight(price="100")
    unpriced = make_hotel(name="No price", price_total=None, rating=4.0)

    selection = select_transport_options(
        [flight], [unpriced], make_request(total_budget=1000.0)
    )

    assert selection.selected_hotel is None
    assert len(selection.notes) == 1


def test_without_budget_selects_quality_without_notes() -> None:
    flight = make_flight(price="100")
    cheap = make_hotel(
        name="Hostel", price_total="60", rating=2.0, hotel_class=2, review_count=50
    )
    nice = make_hotel(
        name="Grand", price_total="500", rating=4.8, hotel_class=5, review_count=1500
    )

    selection = select_transport_options([flight], [cheap, nice], make_request())

    assert selection.selected_hotel is nice
    assert selection.notes == []


def test_flight_quality_prefers_fewer_stops_and_shorter_duration() -> None:
    direct = make_flight(number="D", stops=0, duration=120)
    one_stop = make_flight(number="S", stops=1, duration=200)

    scores = flight_quality_scores([direct, one_stop])

    assert scores[0] > scores[1]


def test_higher_quality_flight_leads_selection() -> None:
    direct = make_flight(number="D", price="300", stops=0, duration=120)
    stopover = make_flight(number="S", price="100", stops=2, duration=400)
    hotel = make_hotel(name="Hotel", price_total="100", rating=4.0)

    selection = select_transport_options(
        [stopover, direct], [hotel], make_request(total_budget=900.0)
    )

    assert selection.selected_flight is direct
    assert selection.flights[0] is direct


def test_round_trip_and_one_way_options_are_preserved() -> None:
    round_trip = make_flight(number="RT", price="200", round_trip=True)
    one_way = make_flight(number="OW", price="100", stops=2, duration=400)
    hotel = make_hotel(name="Hotel", price_total="100", rating=4.0)

    selection = select_transport_options(
        [round_trip, one_way], [hotel], make_request(total_budget=900.0)
    )

    assert len(selection.flights) == 2
    assert round_trip.has_return is True
    assert selection.selected_flight is round_trip
    assert selection.flights[0] is round_trip


def _state(*, budget: float | None, flight: FlightOption, hotels: list[HotelOption]):
    return {
        "request": make_request(total_budget=budget),
        "flight_options": [flight],
        "hotel_options": hotels,
        "places": [],
        "weather": None,
    }


@pytest.mark.asyncio
async def test_rank_hotels_node_selects_and_reports() -> None:
    flight = make_flight(price="100")
    cheap = make_hotel(
        name="Hostel", price_total="60", rating=2.0, hotel_class=2, review_count=50
    )
    nice = make_hotel(
        name="Grand", price_total="500", rating=4.8, hotel_class=5, review_count=1500
    )

    update = await nodes.rank_hotels(
        _state(budget=900.0, flight=flight, hotels=[cheap, nice])
    )

    assert update["hotel_options"][0] is nice
    assert update["selected_flight"] is flight
    assert update["selected_hotel"] is nice


@pytest.mark.asyncio
async def test_rank_hotels_node_reports_unmet_budget() -> None:
    flight = make_flight(price="400")
    hotel = make_hotel(name="Grand", price_total="800", rating=5.0)

    update = await nodes.rank_hotels(
        _state(budget=300.0, flight=flight, hotels=[hotel])
    )

    assert update["selected_hotel"] is hotel
    assert any("budget" in note.lower() for note in update["notes"])


def test_build_travel_plan_leads_with_selected_options() -> None:
    direct = make_flight(number="D", price="300", stops=0)
    stopover = make_flight(number="S", price="100", stops=2, duration=400)
    hotel = make_hotel(name="Hotel", price_total="100", rating=4.0)
    state = _state(budget=900.0, flight=stopover, hotels=[hotel])
    state["flight_options"] = [stopover, direct]
    state["selected_flight"] = direct
    state["selected_hotel"] = hotel

    plan = nodes.build_travel_plan(state)

    assert plan.flight_options[0] is direct
    assert plan.hotel_options[0] is hotel


def test_estimate_total_cost_uses_selected_options() -> None:
    cheap_flight = make_flight(number="C", price="100")
    selected_flight = make_flight(number="S", price="300")
    cheap_hotel = make_hotel(name="Cheap", price_total="100", rating=3.0)
    selected_hotel = make_hotel(name="Chosen", price_total="500", rating=4.5)
    state = {
        "request": make_request(),
        "flight_options": [cheap_flight, selected_flight],
        "hotel_options": [cheap_hotel, selected_hotel],
        "selected_flight": selected_flight,
        "selected_hotel": selected_hotel,
    }

    # 300 + 500, not the cheapest 100 + 100.
    assert nodes._estimate_total_cost(state) == Decimal("800")


def test_estimate_total_cost_missing_selected_price_is_unavailable() -> None:
    flight = make_flight(price="300")
    hotel = make_hotel(name="No price", price_total=None, rating=4.0)
    state = {
        "request": make_request(),
        "selected_flight": flight,
        "selected_hotel": hotel,
    }

    assert nodes._estimate_total_cost(state) is None


def test_estimate_total_cost_currency_mismatch_is_unavailable() -> None:
    flight = make_flight(price="300", currency="EUR")
    hotel = make_hotel(name="USD Hotel", price_total="500", currency="USD")
    state = {
        "request": make_request(currency="EUR"),
        "selected_flight": flight,
        "selected_hotel": hotel,
    }

    assert nodes._estimate_total_cost(state) is None


def test_estimate_total_cost_without_selection_is_unavailable() -> None:
    state = {
        "request": make_request(),
        "flight_options": [make_flight()],
        "hotel_options": [make_hotel(name="Hotel", price_total="100")],
    }

    assert nodes._estimate_total_cost(state) is None
