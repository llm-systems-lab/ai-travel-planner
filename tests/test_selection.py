"""Tests for deterministic combined flight + hotel budget selection."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from travel_agent.flights import flight_quality_scores
from travel_agent.graph import nodes
from travel_agent.hotels import MAX_HOTELS_PER_CATEGORY, group_hotels_by_budget
from travel_agent.schemas import FlightOption, HotelOption, TravelPlan, TravelRequest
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
    price_per_night: str | None = None,
    currency: str | None = "EUR",
    rating: float | None = None,
    hotel_class: int | None = None,
    review_count: int | None = None,
) -> HotelOption:
    return HotelOption(
        name=name,
        price_total=None if price_total is None else Decimal(price_total),
        price_per_night=(None if price_per_night is None else Decimal(price_per_night)),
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


# --- Hotel affordability filtered by the remaining trip budget -------------


def round_trip(price: str) -> FlightOption:
    return make_flight(price=price, round_trip=True)


def test_hotels_below_remaining_budget_are_kept() -> None:
    flight = round_trip("200")  # budget 500 -> remaining 300
    below = make_hotel(name="Below", price_total="100", rating=4.0)
    at = make_hotel(name="At", price_total="300", rating=3.0)

    selection = select_transport_options(
        [flight], [below, at], make_request(total_budget=500.0)
    )

    assert {hotel.name for hotel in selection.hotels} == {"Below", "At"}
    assert selection.selected_hotel in selection.hotels


def test_hotel_exactly_at_remaining_budget_is_kept() -> None:
    flight = round_trip("200")
    hotel = make_hotel(name="Exact", price_total="300")

    selection = select_transport_options(
        [flight], [hotel], make_request(total_budget=500.0)
    )

    assert selection.hotels == [hotel]
    assert selection.selected_hotel is hotel


def test_hotel_above_remaining_budget_is_still_shown() -> None:
    flight = round_trip("200")  # budget 500 -> remaining 300
    within = make_hotel(name="Within", price_total="250", rating=4.0)
    over = make_hotel(name="Over", price_total="301", rating=5.0)

    selection = select_transport_options(
        [flight], [within, over], make_request(total_budget=500.0)
    )

    # The over-budget hotel is preserved; the within-budget hotel leads the list
    # and is selected for the cost estimate.
    names = [hotel.name for hotel in selection.hotels]
    assert names[0] == "Within"
    assert "Over" in names
    assert selection.selected_hotel is within


def test_flight_exceeding_budget_keeps_cheapest_fallback_and_warns() -> None:
    flight = round_trip("600")  # budget 500 -> remaining -100
    cheap = make_hotel(name="Cheap", price_total="50")
    pricey = make_hotel(name="Pricey", price_total="100")

    selection = select_transport_options(
        [flight], [cheap, pricey], make_request(total_budget=500.0)
    )

    # Every hotel is over the (negative) remaining budget, so the cheapest is
    # selected and reported while both are preserved.
    assert selection.hotels[0] is cheap
    assert pricey in selection.hotels
    assert len(selection.hotels) == 2
    assert selection.selected_hotel is cheap
    assert any("budget" in note.lower() for note in selection.notes)


def test_uncomparable_flight_price_leaves_hotels_unfiltered() -> None:
    flight = make_flight(price="100", currency="USD")
    hotels = [
        make_hotel(name="A", price_total="100"),
        make_hotel(name="B", price_total="900"),
    ]

    selection = select_transport_options(
        [flight], hotels, make_request(currency="EUR", total_budget=500.0)
    )

    # No comparable flight price -> the remaining budget is unknown -> no filter.
    assert {hotel.name for hotel in selection.hotels} == {"A", "B"}
    assert selection.selected_flight is None
    assert any("could not be enforced" in note for note in selection.notes)


def test_one_way_priced_flight_does_not_filter_a_round_trip() -> None:
    # Round-trip request, but the flight has no return leg: its price is not a
    # complete round-trip price, so the remaining budget is unknown.
    flight = make_flight(price="200", round_trip=False)
    hotels = [
        make_hotel(name="A", price_total="100"),
        make_hotel(name="B", price_total="900"),
    ]

    selection = select_transport_options(
        [flight], hotels, make_request(total_budget=250.0)
    )

    assert {hotel.name for hotel in selection.hotels} == {"A", "B"}


def test_different_currency_and_unpriced_hotels_are_preserved() -> None:
    flight = round_trip("100")  # budget 500 -> remaining 400
    eur = make_hotel(name="EUR", price_total="300")
    usd = make_hotel(name="USD", price_total="50", currency="USD")
    unknown = make_hotel(name="Unknown", price_total="50", currency=None)

    selection = select_transport_options(
        [flight], [eur, usd, unknown], make_request(total_budget=500.0)
    )

    # Hotels are never dropped for their currency or a missing price; the
    # selected (comparable) hotel leads and the rest are all retained.
    names = [hotel.name for hotel in selection.hotels]
    assert names[0] == "EUR"
    assert set(names) == {"EUR", "USD", "Unknown"}
    assert selection.selected_hotel is eur


def test_total_stay_price_is_used_not_nightly_price() -> None:
    flight = round_trip("200")  # budget 500 -> remaining 300
    high_total = make_hotel(
        name="HighTotal", price_total="400", price_per_night="50", rating=5.0
    )
    within = make_hotel(
        name="Within", price_total="250", price_per_night="80", rating=3.0
    )

    groups = group_hotels_by_budget([high_total, within], Decimal("300"), "EUR")

    # HighTotal's nightly rate (50) fits, but its total stay price (400) does
    # not, so it belongs to a higher tier rather than within budget.
    assert [hotel.name for hotel in groups["within_budget"]] == ["Within"]
    assert [hotel.name for hotel in groups["over_budget"]] == ["HighTotal"]

    selection = select_transport_options(
        [flight], [high_total, within], make_request(total_budget=500.0)
    )
    assert selection.hotels[0] is within
    assert selection.selected_hotel is within


def test_selected_hotel_always_matches_hotel_options() -> None:
    flight = round_trip("200")
    hotels = [
        make_hotel(name="A", price_total="100"),
        make_hotel(name="B", price_total="900"),
        make_hotel(name="C", price_total="250"),
    ]

    for budget in (500.0, 250.0, 100.0):
        selection = select_transport_options(
            [flight], hotels, make_request(total_budget=budget)
        )
        assert selection.selected_hotel is not None
        assert selection.selected_hotel in selection.hotels


@pytest.mark.asyncio
async def test_rank_hotels_node_groups_by_remaining_budget() -> None:
    flight = round_trip("200")
    within = make_hotel(name="Within", price_total="250", rating=4.0)
    over = make_hotel(name="Over", price_total="400", rating=5.0)

    update = await nodes.rank_hotels(
        _state(budget=500.0, flight=flight, hotels=[within, over])
    )

    names = [hotel.name for hotel in update["hotel_options"]]
    # remaining = 300; Over (400) is >30% above it and still shown in a higher
    # tier, but the within-budget hotel leads and is selected.
    assert names[0] == "Within"
    assert "Over" in names
    assert update["selected_hotel"] is within
    assert update["selected_hotel"] in update["hotel_options"]


# --- Confirmed price semantics (round-trip completeness, total vs nightly) ---


def test_round_trip_with_return_is_trusted_for_remaining_budget() -> None:
    # round_trip=True -> has_return=True -> the price is a complete round-trip
    # price and is deducted from the budget.
    flight = make_flight(price="200", round_trip=True)
    within = make_hotel(name="Within", price_total="300")
    over = make_hotel(name="Over", price_total="400")

    selection = select_transport_options(
        [flight], [within, over], make_request(total_budget=500.0)
    )

    # remaining = 500 - 200 = 300. The budget is known, so hotels are tiered:
    # Within is within budget and leads; Over (>30% above 300) is a higher tier.
    names = [hotel.name for hotel in selection.hotels]
    assert names[0] == "Within"
    assert "Over" in names
    assert selection.selected_hotel is within


def test_fallback_uses_total_price_not_nightly_price() -> None:
    flight = round_trip("200")  # budget 250 -> remaining 50
    # cheap per night (5) but expensive in total (100)
    per_night_cheap = make_hotel(
        name="PerNightCheap", price_total="100", price_per_night="5"
    )
    # cheapest by total stay price
    total_cheap = make_hotel(name="TotalCheap", price_total="60", price_per_night="100")

    selection = select_transport_options(
        [flight], [per_night_cheap, total_cheap], make_request(total_budget=250.0)
    )

    # No hotel fits the remaining 50; the fallback is the cheapest by total
    # price (60), not the cheapest nightly rate (5).
    assert selection.hotels[0] is total_cheap
    assert selection.selected_hotel is total_cheap


# --- Budget tiers -----------------------------------------------------------


def test_group_hotels_by_budget_caps_each_tier() -> None:
    hotels = (
        [make_hotel(name=f"Within {index}", price_total="100") for index in range(7)]
        + [make_hotel(name=f"Near {index}", price_total="120") for index in range(4)]
        + [make_hotel(name=f"Over {index}", price_total="500") for index in range(4)]
    )

    groups = group_hotels_by_budget(hotels, Decimal("100"), "EUR")

    assert [hotel.name for hotel in groups["within_budget"]] == [
        "Within 0",
        "Within 1",
        "Within 2",
        "Within 3",
        "Within 4",
        "Within 5",
    ]
    assert [hotel.name for hotel in groups["near_budget"]] == [
        "Near 0",
        "Near 1",
        "Near 2",
    ]
    assert [hotel.name for hotel in groups["over_budget"]] == [
        "Over 0",
        "Over 1",
        "Over 2",
    ]
    assert sum(len(tier) for tier in groups.values()) == 12


def test_group_hotels_by_budget_hides_empty_tiers() -> None:
    groups = group_hotels_by_budget(
        [make_hotel(name="Affordable", price_total="50")], Decimal("100"), "EUR"
    )

    assert set(groups) == {"within_budget"}


def test_group_hotels_by_budget_ignores_other_currency_and_missing_price() -> None:
    hotels = [
        make_hotel(name="EUR", price_total="50"),
        make_hotel(name="USD", price_total="50", currency="USD"),
        make_hotel(name="NoPrice", price_total=None),
    ]

    groups = group_hotels_by_budget(hotels, Decimal("100"), "EUR")

    assert [hotel.name for hotel in groups["within_budget"]] == ["EUR"]


def test_group_hotels_by_budget_deduplicates_across_tiers() -> None:
    hotel = make_hotel(name="Dup", price_total="100")

    groups = group_hotels_by_budget([hotel, hotel], Decimal("100"), "EUR")

    assert [item.name for item in groups["within_budget"]] == ["Dup"]


def test_select_transport_options_preserves_all_hotels() -> None:
    flight = round_trip("200")
    hotels = [
        make_hotel(
            name=f"Hotel {index}",
            price_total=str(50 + index * 20),
            rating=float(index % 5),
        )
        for index in range(20)
    ]

    selection = select_transport_options(
        [flight], hotels, make_request(total_budget=1000.0)
    )

    # No cap and no budget filtering: every parsed hotel is returned exactly once,
    # with the selected hotel first.
    assert len(selection.hotels) == 20
    assert len({id(hotel) for hotel in selection.hotels}) == len(selection.hotels)
    assert selection.selected_hotel in selection.hotels
    assert selection.hotels[0] is selection.selected_hotel


def test_duplicate_hotel_records_are_collapsed_without_a_false_note() -> None:
    flight = round_trip("200")  # budget 500 -> remaining 300
    # The same hotel returned twice at different totals; the affordable copy must
    # win, be selected, and not be duplicated or reported as over budget.
    over = make_hotel(name="Same Hotel", price_total="400", rating=5.0)
    within = make_hotel(name="Same Hotel", price_total="250", rating=5.0)

    selection = select_transport_options(
        [flight], [over, within], make_request(total_budget=500.0)
    )

    assert [hotel.name for hotel in selection.hotels] == ["Same Hotel"]
    assert selection.hotels == [within]
    assert selection.selected_hotel is within
    assert selection.notes == []


# --- Categorised plan response ----------------------------------------------


def test_build_travel_plan_exposes_all_hotels_in_three_categories() -> None:
    flight = round_trip("200")
    cheap = make_hotel(
        name="Cheap", price_total="100", rating=2.0, hotel_class=2, review_count=10
    )
    pricey = make_hotel(
        name="Pricey", price_total="900", rating=5.0, hotel_class=5, review_count=2000
    )
    state = _state(budget=500.0, flight=flight, hotels=[cheap, pricey])
    state["selected_flight"] = flight
    state["selected_hotel"] = cheap

    plan = nodes.build_travel_plan(state)

    assert set(plan.hotel_categories) == {"Budget", "Comfort", "Premium"}
    names = {
        hotel.name for category in plan.hotel_categories.values() for hotel in category
    }
    # The over-budget "Pricey" hotel is still present in the response.
    assert names == {"Cheap", "Pricey"}


# --- Re-selecting a saved hotel ---------------------------------------------


def test_reselect_hotel_recomputes_cost_and_overrun_note_preserving_order() -> None:
    flight = make_flight(price="200")
    cheap = make_hotel(
        name="Cheap", price_total="300", rating=2.0, hotel_class=2, review_count=10
    )
    pricey = make_hotel(
        name="Pricey", price_total="900", rating=5.0, hotel_class=5, review_count=2000
    )
    request = make_request(total_budget=250.0)
    old_note = nodes._budget_overrun_note(flight, cheap, request)
    assert old_note is not None
    categories = {"Budget": [cheap], "Comfort": [], "Premium": [pricey]}
    plan = TravelPlan(
        request=request,
        flight_options=[flight],
        hotel_options=[cheap, pricey],
        hotel_categories=categories,
        selected_flight=flight,
        selected_hotel=cheap,
        estimated_total_cost=Decimal("500"),
        currency="EUR",
        notes=["base note", old_note],
    )

    updated = nodes.reselect_hotel(plan, pricey.id)

    assert updated is not None
    assert updated.selected_hotel is pricey
    # The original ranking and order are preserved: the new selection is not
    # moved to the front of `hotel_options` and the categories are untouched.
    assert [hotel.name for hotel in updated.hotel_options] == ["Cheap", "Pricey"]
    assert updated.hotel_options == plan.hotel_options
    assert updated.hotel_categories == plan.hotel_categories
    assert updated.estimated_total_cost == Decimal("1100")
    assert "base note" in updated.notes
    # The stale overrun note is replaced by exactly one reflecting the new total.
    overruns = [n for n in updated.notes if n.startswith(nodes._OVERRUN_NOTE_PREFIX)]
    assert len(overruns) == 1
    assert "1100 EUR" in overruns[0]


def test_reselect_hotel_unknown_id_returns_none() -> None:
    flight = make_flight(price="200")
    hotel = make_hotel(name="Only", price_total="300")
    plan = TravelPlan(
        request=make_request(),
        flight_options=[flight],
        hotel_options=[hotel],
        selected_flight=flight,
        selected_hotel=hotel,
        currency="EUR",
    )

    assert nodes.reselect_hotel(plan, "does-not-exist") is None


# --- Category display cap + AI recommendation --------------------------------


def test_build_travel_plan_caps_categories_and_records_ai_recommendation() -> None:
    flight = round_trip("200")
    hotels = [
        make_hotel(
            name=f"H{index}",
            price_total="300",
            rating=4.0,
            hotel_class=4,
            review_count=100,
        )
        for index in range(7)
    ]
    state = _state(budget=5000.0, flight=flight, hotels=hotels)
    state["selected_flight"] = flight
    state["selected_hotel"] = hotels[6]

    plan = nodes.build_travel_plan(state)

    # The recommendation is recorded separately from the current selection.
    assert plan.ai_recommended_hotel is hotels[6]
    # Every category is capped for display...
    for category in plan.hotel_categories.values():
        assert len(category) <= MAX_HOTELS_PER_CATEGORY
    # ... yet the selected/recommended hotel stays visible in its category.
    visible = [hotel for group in plan.hotel_categories.values() for hotel in group]
    assert hotels[6] in visible
    # The full set of search results is unchanged.
    assert len(plan.hotel_options) == len(hotels)


def test_reselect_hotel_keeps_ai_recommendation_while_changing_selection() -> None:
    flight = round_trip("200")
    cheap = make_hotel(
        name="Cheap", price_total="100", rating=2.0, hotel_class=2, review_count=10
    )
    pricey = make_hotel(
        name="Pricey", price_total="900", rating=5.0, hotel_class=5, review_count=2000
    )
    state = _state(budget=5000.0, flight=flight, hotels=[cheap, pricey])
    state["selected_flight"] = flight
    state["selected_hotel"] = cheap

    plan = nodes.build_travel_plan(state)
    assert plan.ai_recommended_hotel is cheap

    updated = nodes.reselect_hotel(plan, pricey.id)

    assert updated is not None
    assert updated.selected_hotel is pricey
    # Re-selecting moves the selection but never the AI recommendation.
    assert updated.ai_recommended_hotel is cheap
