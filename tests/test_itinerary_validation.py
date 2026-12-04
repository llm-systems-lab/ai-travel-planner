"""Tests for deterministic itinerary validation (no external calls)."""

from datetime import date, datetime

from travel_agent.graph import nodes
from travel_agent.itinerary import (
    NO_ACTIVITIES_TITLE,
    finalize_itinerary,
    validate_itinerary,
)
from travel_agent.schemas import (
    FlightOption,
    ItineraryActivity,
    ItineraryDay,
    TravelRequest,
)


def make_request() -> TravelRequest:
    return TravelRequest(
        origin="Warsaw, Poland",
        destination="London, United Kingdom",
        departure_date=date(2026, 12, 15),
        return_date=date(2026, 12, 17),
        adults=1,
    )


def activity(
    name: str,
    *,
    time: str | None = None,
    end_time: str | None = None,
    category: str = "tourism.attraction",
    travel: int | None = None,
    meal: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    verified: bool = False,
) -> ItineraryActivity:
    return ItineraryActivity(
        name=name,
        category=category,
        time=time,
        end_time=end_time,
        travel_duration_minutes=travel,
        meal_period=meal,
        latitude=latitude,
        longitude=longitude,
        coordinates_verified=verified,
    )


def test_validate_removes_accommodation_activities() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 15),
            title="Arrival",
            activities=[
                activity("Check-in at Central Hotel", category="accommodation"),
                activity("Tower of London", time="14:00", end_time="16:00"),
            ],
        )
    ]

    validated, notes, _ = validate_itinerary(days, make_request())

    names = [item.name for day in validated for item in day.activities]
    assert names == ["Tower of London"]
    assert any("accommodation" in note.lower() for note in notes)


def test_validate_represents_every_trip_date() -> None:
    validated, notes, _ = validate_itinerary([], make_request())

    assert [day.date for day in validated] == [
        date(2026, 12, 15),
        date(2026, 12, 16),
        date(2026, 12, 17),
    ]
    assert len([note for note in notes if "No activities were planned" in note]) == 3
    assert any("No flight options were found" in note for note in notes)


def test_validate_drops_days_outside_trip() -> None:
    days = [ItineraryDay(date=date(2026, 12, 20), title="Extra", activities=[])]

    validated, notes, _ = validate_itinerary(days, make_request())

    assert date(2026, 12, 20) not in [day.date for day in validated]
    assert any("outside the trip" in note for note in notes)


def test_validate_flags_overlapping_activities() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("Museum", time="09:00", end_time="11:00"),
                activity("Gallery", time="10:00", end_time="12:00"),
                activity("Lunch", time="12:30", end_time="13:30"),
            ],
        )
    ]

    validated, _, issues = validate_itinerary(days, make_request())

    assert any("overlaps" in issue for issue in issues)

    finalized, fallback_notes = finalize_itinerary(validated, make_request())
    names = [item.name for day in finalized for item in day.activities]
    assert names == ["Museum", "Lunch"]
    assert any("overlaps the previous activity" in note for note in fallback_notes)


def test_validate_keeps_non_overlapping_activities() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("Museum", time="09:00", end_time="11:00"),
                activity("Lunch", time="12:00", end_time="13:00"),
            ],
        )
    ]

    validated, _, issues = validate_itinerary(days, make_request())

    assert issues == []
    assert [item.name for day in validated for item in day.activities] == [
        "Museum",
        "Lunch",
    ]


def test_validate_flags_missing_end_time_but_keeps_activity() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[activity("Mystery", time="09:00")],
        )
    ]

    validated, _, issues = validate_itinerary(days, make_request())

    assert any("no valid start and end time" in issue for issue in issues)
    assert [item.name for day in validated for item in day.activities] == ["Mystery"]

    finalized, fallback_notes = finalize_itinerary(validated, make_request())
    assert [item.name for day in finalized for item in day.activities] == []
    assert any("no valid start and end time" in note for note in fallback_notes)
    assert any("Mystery" in note and "2026-12-16" in note for note in fallback_notes)


def test_finalize_reports_flight_time_violations_distinctly() -> None:
    flights = [
        FlightOption(
            airline="LOT",
            departure_airport="WAW",
            arrival_airport="LHR",
            departure_at=datetime(2026, 12, 15, 6, 0),
            arrival_at=datetime(2026, 12, 15, 9, 0),
            duration_minutes=180,
            stops=0,
            price=1,
            currency="PLN",
        )
    ]
    days = [
        ItineraryDay(
            date=date(2026, 12, 15),
            title="Arrival",
            activities=[
                activity("TooEarly", time="09:30", end_time="11:00"),
                activity("Fine", time="12:00", end_time="13:00"),
            ],
        )
    ]

    finalized, notes = finalize_itinerary(days, make_request(), flights)

    names = [item.name for day in finalized for item in day.activities]
    assert names == ["Fine"]
    assert any("flight arrival buffer" in note for note in notes)
    assert any("TooEarly" in note for note in notes)


def test_finalize_keeps_valid_activities_and_reports_only_invalid() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("Good", time="09:00", end_time="10:00"),
                activity("Bad", time="not-a-time"),
            ],
        )
    ]

    finalized, notes = finalize_itinerary(days, make_request())

    names = [item.name for day in finalized for item in day.activities]
    assert names == ["Good"]
    assert any("Bad" in note for note in notes)


def test_validate_accounts_for_travel_time() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("Museum", time="09:00", end_time="10:00"),
                activity("Gallery", time="10:10", end_time="11:00", travel=30),
            ],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request())

    assert any("overlaps" in issue for issue in issues)


def test_validate_travel_time_is_ignored_without_duration() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("Museum", time="09:00", end_time="10:00"),
                activity("Gallery", time="10:10", end_time="11:00"),
            ],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request())

    assert issues == []


def test_validate_enforces_arrival_time() -> None:
    flights = [
        FlightOption(
            airline="LOT",
            departure_airport="WAW",
            arrival_airport="LHR",
            departure_at=datetime(2026, 12, 15, 6, 0),
            arrival_at=datetime(2026, 12, 15, 9, 0),
            duration_minutes=180,
            stops=0,
            price=1,
            currency="PLN",
        )
    ]
    days = [
        ItineraryDay(
            date=date(2026, 12, 15),
            title="Arrival",
            activities=[activity("Museum", time="09:30", end_time="11:00")],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request(), flights)

    assert any("arrival buffer" in issue for issue in issues)


def test_validate_enforces_departure_time() -> None:
    flights = [
        FlightOption(
            airline="LOT",
            departure_airport="LHR",
            arrival_airport="WAW",
            departure_at=datetime(2026, 12, 17, 18, 0),
            arrival_at=datetime(2026, 12, 17, 21, 0),
            duration_minutes=180,
            stops=0,
            price=1,
            currency="PLN",
        )
    ]
    days = [
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[activity("Museum", time="16:00", end_time="17:00")],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request(), flights)

    assert any("departure buffer" in issue for issue in issues)


def test_validate_missing_flight_times_adds_note() -> None:
    flights = [
        FlightOption(
            airline="LOT",
            departure_airport="WAW",
            arrival_airport="LHR",
            departure_at=datetime(2026, 12, 16, 6, 0),
            arrival_at=datetime(2026, 12, 16, 9, 0),
            duration_minutes=180,
            stops=0,
            price=1,
            currency="PLN",
        )
    ]

    _, notes, issues = validate_itinerary([], make_request(), flights)

    assert any("arrival time is known" in note for note in notes)
    assert not any("arrival buffer" in issue for issue in issues)


def test_validate_flags_activity_before_late_arrival_buffer() -> None:
    flights = [
        FlightOption(
            airline="LOT",
            departure_airport="WAW",
            arrival_airport="LHR",
            departure_at=datetime(2026, 12, 15, 20, 0),
            arrival_at=datetime(2026, 12, 15, 23, 30),
            duration_minutes=210,
            stops=0,
            price=1,
            currency="PLN",
        )
    ]
    days = [
        ItineraryDay(
            date=date(2026, 12, 15),
            title="Arrival",
            activities=[activity("Museum", time="09:00", end_time="11:00")],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request(), flights)

    assert any("arrival buffer" in issue for issue in issues)


def test_validate_flags_activity_after_early_departure_buffer() -> None:
    flights = [
        FlightOption(
            airline="LOT",
            departure_airport="LHR",
            arrival_airport="WAW",
            departure_at=datetime(2026, 12, 17, 1, 0),
            arrival_at=datetime(2026, 12, 17, 4, 0),
            duration_minutes=180,
            stops=0,
            price=1,
            currency="PLN",
        )
    ]
    days = [
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[activity("Museum", time="00:30", end_time="01:00")],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request(), flights)

    assert any("departure buffer" in issue for issue in issues)


def test_finalize_drops_accommodation_entries() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 15),
            title="Arrival",
            activities=[
                activity("Check-in at Central Hotel", category="accommodation"),
                activity("Tower of London", time="14:00", end_time="16:00"),
            ],
        )
    ]

    finalized, notes = finalize_itinerary(days, make_request())

    names = [item.name for day in finalized for item in day.activities]
    assert names == ["Tower of London"]
    assert any("accommodation" in note.lower() for note in notes)


def test_validate_requires_meal_period_for_restaurants() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity(
                    "Lemonia",
                    time="12:00",
                    end_time="13:00",
                    category="catering.restaurant",
                )
            ],
        )
    ]

    validated, _, issues = validate_itinerary(days, make_request())

    assert any("meal period" in issue for issue in issues)

    finalized, fallback_notes = finalize_itinerary(validated, make_request())
    assert [item.name for day in finalized for item in day.activities] == []
    assert any("meal period" in note for note in fallback_notes)


def test_validate_rejects_duplicate_meal_periods() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity(
                    "Lunch A",
                    time="12:00",
                    end_time="13:00",
                    category="catering.restaurant",
                    meal="lunch",
                ),
                activity(
                    "Lunch B",
                    time="13:30",
                    end_time="14:30",
                    category="catering.restaurant",
                    meal="lunch",
                ),
            ],
        )
    ]

    validated, _, issues = validate_itinerary(days, make_request())

    assert any("duplicates the lunch meal" in issue for issue in issues)

    finalized, _ = finalize_itinerary(validated, make_request())
    names = [item.name for day in finalized for item in day.activities]
    assert names == ["Lunch A"]


def test_validate_allows_one_restaurant_per_meal_period() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity(
                    "Breakfast Place",
                    time="08:00",
                    end_time="09:00",
                    category="catering.restaurant",
                    meal="breakfast",
                ),
                activity(
                    "Lunch Place",
                    time="12:00",
                    end_time="13:00",
                    category="catering.restaurant",
                    meal="lunch",
                ),
                activity(
                    "Dinner Place",
                    time="19:00",
                    end_time="20:00",
                    category="catering.restaurant",
                    meal="dinner",
                ),
            ],
        )
    ]

    validated, _, issues = validate_itinerary(days, make_request())

    assert issues == []

    finalized, _ = finalize_itinerary(validated, make_request())
    names = [item.name for day in finalized for item in day.activities]
    assert names == ["Breakfast Place", "Lunch Place", "Dinner Place"]


def test_validate_ignores_meal_period_on_non_restaurant() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity(
                    "Museum",
                    time="09:00",
                    end_time="10:00",
                    category="entertainment.museum",
                    meal="lunch",
                )
            ],
        )
    ]

    validated, _, issues = validate_itinerary(days, make_request())

    assert issues == []

    finalized, _ = finalize_itinerary(validated, make_request())
    assert [item.name for day in finalized for item in day.activities] == ["Museum"]


def make_flight(
    *,
    arrival_day: int = 15,
    arrival_hour: int = 9,
    departure_day: int = 17,
    departure_hour: int = 18,
) -> FlightOption:
    return FlightOption(
        airline="LOT",
        departure_airport="WAW",
        arrival_airport="LHR",
        departure_at=datetime(2026, 12, departure_day, departure_hour, 0),
        arrival_at=datetime(2026, 12, arrival_day, arrival_hour, 0),
        duration_minutes=180,
        stops=0,
        price=1,
        currency="PLN",
    )


def test_validate_no_flights_notes_and_conservative_days() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 15),
            title="Arrival",
            activities=[
                activity("Tower of London", time="15:00", end_time="17:00"),
                activity("British Museum", time="17:30", end_time="18:30"),
            ],
        ),
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[activity("Gallery", time="12:00", end_time="13:00")],
        ),
    ]

    validated, notes, issues = validate_itinerary(days, make_request())

    assert any("No flight options were found" in note for note in notes)
    assert any("extra activity" in issue for issue in issues)
    assert any("kept free" in issue for issue in issues)

    finalized, _ = finalize_itinerary(validated, make_request())
    arrival = next(day for day in finalized if day.date == date(2026, 12, 15))
    departure = next(day for day in finalized if day.date == date(2026, 12, 17))
    assert [item.name for item in arrival.activities] == ["Tower of London"]
    assert departure.activities == []


def test_arrival_day_unknown_allows_single_late_activity() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 15),
            title="Arrival",
            activities=[activity("Museum", time="15:00", end_time="16:00")],
        )
    ]

    validated, _, issues = validate_itinerary(days, make_request())

    assert issues == []
    finalized, _ = finalize_itinerary(validated, make_request())
    assert [item.name for day in finalized for item in day.activities] == ["Museum"]


def test_arrival_day_unknown_rejects_early_activity() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 15),
            title="Arrival",
            activities=[activity("Museum", time="10:00", end_time="11:00")],
        )
    ]

    validated, _, issues = validate_itinerary(days, make_request())

    assert any("arrival day allows only a later activity" in issue for issue in issues)

    finalized, _ = finalize_itinerary(validated, make_request())
    assert [item.name for day in finalized for item in day.activities] == []


def test_arrival_day_unknown_rejects_second_activity() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 15),
            title="Arrival",
            activities=[
                activity("First", time="15:00", end_time="16:00"),
                activity("Second", time="17:00", end_time="18:00"),
            ],
        )
    ]

    validated, _, issues = validate_itinerary(days, make_request())

    assert any("extra activity" in issue for issue in issues)

    finalized, _ = finalize_itinerary(validated, make_request())
    assert [item.name for day in finalized for item in day.activities] == ["First"]


def test_return_day_unknown_keeps_day_free() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[activity("Gallery", time="12:00", end_time="13:00")],
        )
    ]

    validated, _, issues = validate_itinerary(days, make_request())

    assert any("kept free" in issue for issue in issues)

    finalized, _ = finalize_itinerary(validated, make_request())
    assert all(day.activities == [] for day in finalized)


def test_flight_options_missing_arrival_time_note() -> None:
    flights = [make_flight(arrival_day=16)]

    _, notes, _ = validate_itinerary([], make_request(), flights)

    assert any("no outbound arrival time is known" in note for note in notes)


def test_flight_options_missing_departure_time_note() -> None:
    flights = [make_flight(departure_day=16)]

    _, notes, _ = validate_itinerary([], make_request(), flights)

    assert any("no return departure time is known" in note for note in notes)


def test_known_flight_times_skip_conservative_rules() -> None:
    flights = [make_flight(arrival_hour=8, departure_hour=20)]
    days = [
        ItineraryDay(
            date=date(2026, 12, 15),
            title="Arrival",
            activities=[activity("Museum", time="09:30", end_time="11:00")],
        ),
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[activity("Gallery", time="12:00", end_time="13:00")],
        ),
    ]

    _, _, issues = validate_itinerary(days, make_request(), flights)

    assert not any("kept free" in issue for issue in issues)
    assert not any("arrival day allows" in issue for issue in issues)
    assert issues == []


def test_intermediate_days_unaffected_by_unknown_times() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("A", time="09:00", end_time="10:00"),
                activity("B", time="11:00", end_time="12:00"),
                activity("C", time="14:00", end_time="15:00"),
            ],
        )
    ]

    validated, _, issues = validate_itinerary(days, make_request())

    assert issues == []
    finalized, _ = finalize_itinerary(validated, make_request())
    day = next(day for day in finalized if day.date == date(2026, 12, 16))
    assert [item.name for item in day.activities] == ["A", "B", "C"]


def _gap_request(pace: str) -> TravelRequest:
    return make_request().model_copy(update={"travel_pace": pace})


def test_validate_flags_large_unexplained_gap() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("A", time="09:00", end_time="10:00"),
                activity("B", time="15:00", end_time="16:00"),
            ],
        )
    ]

    validated, _, issues = validate_itinerary(days, make_request())

    assert any("gap" in issue for issue in issues)
    # The activity is kept (soft warning, not dropped).
    day = next(day for day in validated if day.date == date(2026, 12, 16))
    assert [item.name for item in day.activities] == ["A", "B"]


def test_finalize_does_not_drop_activity_for_gap_warning() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("A", time="09:00", end_time="10:00"),
                activity("B", time="15:00", end_time="16:00"),
            ],
        )
    ]

    finalized, notes = finalize_itinerary(days, make_request())

    day = next(day for day in finalized if day.date == date(2026, 12, 16))
    assert [item.name for item in day.activities] == ["A", "B"]
    assert not any("gap" in note for note in notes)


def test_validate_does_not_flag_reasonable_gap() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("A", time="09:00", end_time="10:00"),
                activity("B", time="11:00", end_time="12:00"),
            ],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request())

    assert issues == []


def test_validate_ignores_gaps_around_meals() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity(
                    "Breakfast",
                    time="08:00",
                    end_time="09:00",
                    category="catering.restaurant",
                    meal="breakfast",
                ),
                activity(
                    "Lunch",
                    time="13:00",
                    end_time="14:00",
                    category="catering.restaurant",
                    meal="lunch",
                ),
                activity(
                    "Dinner",
                    time="20:00",
                    end_time="21:00",
                    category="catering.restaurant",
                    meal="dinner",
                ),
            ],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request())

    assert issues == []


def test_validate_gap_accounts_for_travel_time() -> None:
    within = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("A", time="09:00", end_time="10:00"),
                activity("B", time="14:00", end_time="15:00", travel=120),
            ],
        )
    ]
    beyond = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("A", time="09:00", end_time="10:00"),
                activity("B", time="14:00", end_time="15:00"),
            ],
        )
    ]

    _, _, within_issues = validate_itinerary(within, make_request())
    _, _, beyond_issues = validate_itinerary(beyond, make_request())

    assert within_issues == []
    assert any("gap" in issue for issue in beyond_issues)


def test_gap_threshold_is_pace_aware() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("A", time="09:00", end_time="10:00"),
                activity("B", time="13:20", end_time="14:20"),
            ],
        )
    ]

    _, _, packed_issues = validate_itinerary(days, _gap_request("packed"))
    _, _, moderate_issues = validate_itinerary(days, _gap_request("moderate"))
    _, _, relaxed_issues = validate_itinerary(days, _gap_request("relaxed"))

    assert any("gap" in issue for issue in packed_issues)
    assert any("gap" in issue for issue in moderate_issues)
    assert relaxed_issues == []


def test_validate_allows_restaurant_within_meal_window() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity(
                    "Lunch Place",
                    time="13:00",
                    end_time="14:00",
                    category="catering.restaurant",
                    meal="lunch",
                )
            ],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request())

    assert issues == []


def test_validate_flags_restaurant_outside_meal_window() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity(
                    "Late Lunch",
                    time="16:00",
                    end_time="17:00",
                    category="catering.restaurant",
                    meal="lunch",
                )
            ],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request())

    assert any("outside" in issue and "lunch" in issue for issue in issues)


def test_validate_flags_restaurant_walking_transfer_conflict() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("Museum", time="09:00", end_time="12:30"),
                activity(
                    "Lunch",
                    time="13:00",
                    end_time="14:00",
                    category="catering.restaurant",
                    meal="lunch",
                    travel=60,
                ),
            ],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request())

    assert any("walk from 'Museum'" in issue for issue in issues)


def test_finalize_excludes_unresolved_out_of_window_restaurant() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("Museum", time="09:00", end_time="10:00"),
                activity(
                    "Late Lunch",
                    time="16:00",
                    end_time="17:00",
                    category="catering.restaurant",
                    meal="lunch",
                ),
            ],
        )
    ]

    finalized, notes = finalize_itinerary(days, make_request())

    day = next(day for day in finalized if day.date == date(2026, 12, 16))
    assert [item.name for item in day.activities] == ["Museum"]
    assert any("Late Lunch" in note and "outside" in note for note in notes)


def test_validate_unknown_transfer_is_not_treated_as_zero() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity(
                    "A",
                    time="09:00",
                    end_time="10:00",
                    latitude=51.5,
                    longitude=-0.1,
                    verified=False,
                ),
                activity(
                    "B",
                    time="10:00",
                    end_time="11:00",
                    latitude=51.51,
                    longitude=-0.11,
                    verified=False,
                ),
            ],
        )
    ]

    validated, notes, issues = validate_itinerary(days, make_request())

    # Not rejected, and a clear diagnostic is emitted (not a silent zero).
    assert issues == []
    assert any("could not be verified" in note for note in notes)
    day = next(day for day in validated if day.date == date(2026, 12, 16))
    assert [item.name for item in day.activities] == ["A", "B"]


def test_unknown_transfer_warning_distinguishes_reason() -> None:
    unverified = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity(
                    "A", time="09:00", end_time="10:00", latitude=1.0, longitude=2.0
                ),
                activity(
                    "B",
                    time="10:00",
                    end_time="11:00",
                    latitude=1.1,
                    longitude=2.1,
                ),
            ],
        )
    ]
    verified = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity(
                    "A",
                    time="09:00",
                    end_time="10:00",
                    latitude=1.0,
                    longitude=2.0,
                    verified=True,
                ),
                activity(
                    "B",
                    time="10:00",
                    end_time="11:00",
                    latitude=1.1,
                    longitude=2.1,
                    verified=True,
                ),
            ],
        )
    ]

    _, unverified_notes, _ = validate_itinerary(unverified, make_request())
    _, verified_notes, _ = validate_itinerary(verified, make_request())

    assert any("unverified coordinates" in note for note in unverified_notes)
    assert any("route data unavailable" in note for note in verified_notes)


def test_validate_no_transfer_warning_without_coordinates() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity("A", time="09:00", end_time="10:00"),
                activity("B", time="10:00", end_time="11:00"),
            ],
        )
    ]

    _, notes, _ = validate_itinerary(days, make_request())

    assert not any("could not be verified" in note for note in notes)


def test_finalize_keeps_activities_with_unknown_transfer() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[
                activity(
                    "A", time="09:00", end_time="10:00", latitude=1.0, longitude=2.0
                ),
                activity(
                    "B",
                    time="10:00",
                    end_time="11:00",
                    latitude=1.1,
                    longitude=2.1,
                ),
            ],
        )
    ]

    finalized, _ = finalize_itinerary(days, make_request())

    day = next(day for day in finalized if day.date == date(2026, 12, 16))
    assert [item.name for item in day.activities] == ["A", "B"]


def make_round_trip_flight(*, return_hour: int = 18) -> FlightOption:
    return make_flight().model_copy(
        update={
            "departure_at": datetime(2026, 12, 15, 8, 0),
            "arrival_at": datetime(2026, 12, 15, 11, 0),
            "return_departure_at": datetime(2026, 12, 17, return_hour, 0),
            "return_arrival_at": datetime(2026, 12, 17, 21, 0),
        }
    )


def test_round_trip_return_departure_enforces_buffer() -> None:
    flights = [make_round_trip_flight(return_hour=18)]
    days = [
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[activity("Late", time="14:00", end_time="15:30")],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request(), flights)

    assert any("departure buffer" in issue for issue in issues)


def test_round_trip_return_departure_allows_activity_before_buffer() -> None:
    flights = [make_round_trip_flight(return_hour=18)]
    days = [
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[activity("Early", time="13:00", end_time="15:00")],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request(), flights)

    assert issues == []


def test_round_trip_outbound_departure_is_not_used_as_return() -> None:
    # Outbound departure is 08:00 on 12-15; the return departure is 18:00 on
    # 12-17. An activity ending at 15:00 is valid only if the return departure
    # (not the outbound one) is used.
    flights = [make_round_trip_flight(return_hour=18)]
    days = [
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[activity("Sightseeing", time="14:00", end_time="15:00")],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request(), flights)

    assert issues == []


def test_round_trip_without_return_departure_is_conservative() -> None:
    option = make_flight().model_copy(
        update={
            "departure_at": datetime(2026, 12, 15, 8, 0),
            "arrival_at": datetime(2026, 12, 15, 11, 0),
        }
    )
    days = [
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[activity("Any", time="12:00", end_time="13:00")],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request(), [option])

    assert any("kept free" in issue for issue in issues)


# --- Trip-date coverage and honest empty days ------------------------------


def test_validate_covers_every_trip_date_once_in_order() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[activity("B", time="09:00", end_time="10:00")],
        ),
        ItineraryDay(
            date=date(2026, 12, 15),
            title="Arrival",
            activities=[activity("A", time="15:00", end_time="16:00")],
        ),
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[activity("C", time="09:00", end_time="10:00")],
        ),
    ]

    validated, notes, _ = validate_itinerary(days, make_request())

    assert [day.date for day in validated] == [
        date(2026, 12, 15),
        date(2026, 12, 16),
        date(2026, 12, 17),
    ]
    assert [day.title for day in validated] == ["Arrival", "Day 2", "Departure"]
    assert [a.name for day in validated for a in day.activities] == ["A", "B", "C"]
    assert not any("No activities were planned" in note for note in notes)


def test_validate_missing_dates_are_kept_and_not_labelled_free() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[activity("Museum", time="09:00", end_time="10:00")],
        )
    ]

    validated, notes, _ = validate_itinerary(days, make_request())

    assert [day.date for day in validated] == [
        date(2026, 12, 15),
        date(2026, 12, 16),
        date(2026, 12, 17),
    ]
    empty_days = [day for day in validated if not day.activities]
    assert {day.date for day in empty_days} == {date(2026, 12, 15), date(2026, 12, 17)}
    # Empty days are represented neutrally, never as a planned free day.
    assert all(day.title == NO_ACTIVITIES_TITLE for day in empty_days)
    titles = " ".join(day.title for day in validated).lower()
    assert "free" not in titles and "exploration" not in titles
    assert sum("No activities were planned" in note for note in notes) == 2


def test_validate_duplicate_dates_collapse_to_one_keeping_richest() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Thin",
            activities=[activity("A1", time="09:00", end_time="10:00")],
        ),
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Rich",
            activities=[
                activity("B1", time="11:00", end_time="12:00"),
                activity("B2", time="13:00", end_time="14:00"),
            ],
        ),
    ]

    validated, notes, _ = validate_itinerary(days, make_request())

    same_date_days = [day for day in validated if day.date == date(2026, 12, 16)]
    assert len(same_date_days) == 1
    assert [a.name for a in same_date_days[0].activities] == ["B1", "B2"]
    assert sum("duplicate" in note for note in notes) == 1


def test_validate_drops_activities_outside_the_trip_period() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 17),
            title="Departure",
            activities=[activity("InRange", time="09:00", end_time="10:00")],
        ),
        ItineraryDay(
            date=date(2026, 12, 20),
            title="Extra",
            activities=[activity("OutOfRange", time="09:00", end_time="10:00")],
        ),
    ]

    validated, notes, _ = validate_itinerary(days, make_request())

    assert all(day.date != date(2026, 12, 20) for day in validated)
    assert "OutOfRange" not in [a.name for day in validated for a in day.activities]
    assert any("outside the trip" in note for note in notes)


def test_validate_empty_planned_day_is_not_labelled_free_exploration() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16), title="Free Exploration Day", activities=[]
        )
    ]

    validated, notes, _ = validate_itinerary(days, make_request())

    day = next(day for day in validated if day.date == date(2026, 12, 16))
    assert day.activities == []
    assert day.title == NO_ACTIVITIES_TITLE
    assert any("No activities were planned" in note for note in notes)


def test_finalize_relabels_day_left_empty() -> None:
    days = [
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Free Exploration Day",
            activities=[activity("Mystery", time="09:00")],  # invalid: no end time
        )
    ]

    finalized, notes = finalize_itinerary(days, make_request())

    day = next(day for day in finalized if day.date == date(2026, 12, 16))
    assert day.activities == []
    assert day.title == NO_ACTIVITIES_TITLE
    assert any("No activities remain" in note for note in notes)


def test_validate_crosses_month_and_year_boundary() -> None:
    request = TravelRequest(
        origin="Warsaw, Poland",
        destination="London, United Kingdom",
        departure_date=date(2026, 12, 30),
        return_date=date(2027, 1, 2),
        adults=1,
    )

    validated, _, _ = validate_itinerary([], request)

    assert [day.date for day in validated] == [
        date(2026, 12, 30),
        date(2026, 12, 31),
        date(2027, 1, 1),
        date(2027, 1, 2),
    ]


def test_final_plan_preserves_all_dates_and_activities() -> None:
    request = make_request()
    days = [
        ItineraryDay(
            date=date(2026, 12, 15),
            title="Arrival",
            activities=[activity("A", time="15:00", end_time="16:00")],
        ),
        ItineraryDay(
            date=date(2026, 12, 16),
            title="Day 2",
            activities=[activity("B", time="09:00", end_time="10:00")],
        ),
        # 2026-12-17 omitted by the model.
    ]

    validated, _, _ = validate_itinerary(days, request)
    finalized, _ = finalize_itinerary(validated, request)
    state = {
        "request": request,
        "itinerary": finalized,
        "flight_options": [],
        "hotel_options": [],
        "places": [],
        "notes": [],
    }

    plan = nodes.build_travel_plan(state)

    assert [day.date for day in plan.itinerary] == [
        date(2026, 12, 15),
        date(2026, 12, 16),
        date(2026, 12, 17),
    ]
    assert [a.name for day in plan.itinerary for a in day.activities] == ["A", "B"]
