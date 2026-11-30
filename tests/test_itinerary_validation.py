"""Tests for deterministic itinerary validation (no external calls)."""

from datetime import date, datetime

from travel_agent.itinerary import finalize_itinerary, validate_itinerary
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
) -> ItineraryActivity:
    return ItineraryActivity(
        name=name,
        category=category,
        time=time,
        end_time=end_time,
        travel_duration_minutes=travel,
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
    assert len(notes) == 3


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
                activity("Museum", time="09:00", end_time="10:00", travel=30),
                activity("Gallery", time="10:10", end_time="11:00"),
            ],
        )
    ]

    _, _, issues = validate_itinerary(days, make_request())

    assert any("overlaps" in issue for issue in issues)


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
