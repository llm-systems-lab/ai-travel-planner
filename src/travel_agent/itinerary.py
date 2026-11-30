"""Deterministic itinerary validation for the Itinerary Agent.

Pure-Python checks applied to the LLM's structured output. ``validate_itinerary``
keeps activities but reports correctable issues (missing/malformed times,
overlaps, flight-time violations) so the bounded correction loop can repair
them; ``finalize_itinerary`` drops anything still invalid afterwards. No API or
LLM calls.
"""

from datetime import date, time

from travel_agent.schemas import (
    FlightOption,
    ItineraryActivity,
    ItineraryDay,
    TravelRequest,
)

_ACCOMMODATION_WORDS = (
    "hotel",
    "hostel",
    "motel",
    "accommodation",
    "lodging",
    "check-in",
    "check in",
    "checkin",
    "check-out",
    "check out",
    "checkout",
)

# Conservative buffers used when airport coordinates are unavailable.
ARRIVAL_BUFFER_MINUTES = 90
DEPARTURE_BUFFER_MINUTES = 180


def _is_accommodation(activity: ItineraryActivity) -> bool:
    text = f"{activity.name} {activity.category}".lower()
    return any(word in text for word in _ACCOMMODATION_WORDS)


def _parse_time(value: str | None) -> time | None:
    if not value:
        return None
    text = value.strip().split("-")[0].strip()
    try:
        return time.fromisoformat(text)
    except ValueError:
        return None


def _minutes(moment: time) -> int:
    """Return minutes since midnight for a parsed time."""
    return moment.hour * 60 + moment.minute


def _start_minutes(activity: ItineraryActivity) -> int | None:
    start = _parse_time(activity.time)
    return _minutes(start) if start is not None else None


def _end_minutes(activity: ItineraryActivity) -> int | None:
    end = _parse_time(activity.end_time)
    if end is not None:
        return _minutes(end)
    start = _parse_time(activity.time)
    if start is not None and activity.duration_minutes:
        return _minutes(start) + activity.duration_minutes
    return None


def _format_minutes(total: int) -> str:
    """Format minutes since midnight as ``HH:MM``.

    The value is not wrapped to a single day, so a bound that crosses midnight
    (for example an arrival buffer) is shown as its true offset.
    """
    sign = "-" if total < 0 else ""
    magnitude = abs(total)
    return f"{sign}{magnitude // 60:02d}:{magnitude % 60:02d}"


def _trip_dates(request: TravelRequest) -> list[date]:
    days: list[date] = []
    current = request.departure_date
    while current <= request.return_date:
        days.append(current)
        current = date.fromordinal(current.toordinal() + 1)
    return days


def _flight_constraints(
    flights: list[FlightOption], request: TravelRequest
) -> tuple[time | None, time | None]:
    """Return ``(arrival_time, departure_time)`` from known flight timestamps."""
    arrival: time | None = None
    departure: time | None = None
    for option in flights:
        if option.arrival_at.date() == request.departure_date:
            moment = option.arrival_at.time()
            if arrival is None or moment < arrival:
                arrival = moment
        if option.departure_at.date() == request.return_date:
            moment = option.departure_at.time()
            if departure is None or moment > departure:
                departure = moment
    return arrival, departure


def _invalid_reason(
    activity: ItineraryActivity,
    day: date,
    request: TravelRequest,
    arrival: int | None,
    departure: int | None,
    previous_end: int | None,
) -> str | None:
    """Return why the activity is invalid, or ``None`` when it is valid.

    Times are compared as unbounded minutes since midnight so that buffers and
    travel time crossing midnight are handled correctly.
    """
    start = _start_minutes(activity)
    end = _end_minutes(activity)
    if start is None or end is None:
        return "has no valid start and end time"
    if end <= start:
        return "ends before it starts"
    if previous_end is not None and start < previous_end:
        return "overlaps the previous activity"
    if day == request.departure_date and arrival is not None:
        earliest = arrival + ARRIVAL_BUFFER_MINUTES
        if start < earliest:
            return (
                f"starts before the flight arrival buffer ({_format_minutes(earliest)})"
            )
    if day == request.return_date and departure is not None:
        latest = departure - DEPARTURE_BUFFER_MINUTES
        if end > latest:
            return f"ends after the departure buffer ({_format_minutes(latest)})"
    return None


def _flight_notes(flights: list[FlightOption], request: TravelRequest) -> list[str]:
    """Note when flight timestamps are missing for the arrival/departure days."""
    notes: list[str] = []
    arrival_time, departure_time = _flight_constraints(flights, request)
    if flights and arrival_time is None:
        notes.append(
            "No outbound arrival time is known; arrival-day scheduling may need "
            "adjustment once flight times are available."
        )
    if flights and departure_time is None:
        notes.append(
            "No return departure time is known; departure-day scheduling may "
            "need adjustment once flight times are available."
        )
    return notes


def validate_itinerary(
    days: list[ItineraryDay],
    request: TravelRequest,
    flights: list[FlightOption] | None = None,
) -> tuple[list[ItineraryDay], list[str], list[str]]:
    """Validate an itinerary, keeping activities and flagging correctable issues."""
    notes: list[str] = []
    issues: list[str] = []
    trip_dates = _trip_dates(request)
    allowed = set(trip_dates)
    resolved_flights = flights or []
    arrival_time, departure_time = _flight_constraints(resolved_flights, request)
    notes.extend(_flight_notes(resolved_flights, request))
    arrival = _minutes(arrival_time) if arrival_time is not None else None
    departure = _minutes(departure_time) if departure_time is not None else None

    by_date: dict[date, ItineraryDay] = {}
    for day in days:
        if day.date not in allowed:
            notes.append(f"Dropped itinerary day {day.date} outside the trip dates.")
            continue
        by_date[day.date] = day

    result: list[ItineraryDay] = []
    for trip_date in trip_dates:
        planned = by_date.get(trip_date)
        if planned is None:
            notes.append(f"No activities were planned for {trip_date}.")
            result.append(ItineraryDay(date=trip_date, title="Free day", activities=[]))
            continue

        activities: list[ItineraryActivity] = []
        previous_end: int | None = None
        for activity in planned.activities:
            if _is_accommodation(activity):
                notes.append(
                    f"Removed accommodation entry '{activity.name}' from {trip_date}."
                )
                continue

            reason = _invalid_reason(
                activity, trip_date, request, arrival, departure, previous_end
            )
            if reason is not None:
                issues.append(f"Activity '{activity.name}' on {trip_date} {reason}.")
                activities.append(activity)
                continue

            activities.append(activity)
            end = _end_minutes(activity) or 0
            previous_end = end + (activity.travel_duration_minutes or 0)

        result.append(
            ItineraryDay(date=planned.date, title=planned.title, activities=activities)
        )

    return result, notes, issues


def finalize_itinerary(
    days: list[ItineraryDay],
    request: TravelRequest,
    flights: list[FlightOption] | None = None,
) -> tuple[list[ItineraryDay], list[str]]:
    """Drop activities that are still invalid after correction attempts.

    Every exclusion is reported with the activity name, its date and the exact
    reason, so unresolved problems are never hidden. Valid activities are kept
    and no replacement activity is invented.
    """
    notes: list[str] = []
    result: list[ItineraryDay] = []
    arrival_time, departure_time = _flight_constraints(flights or [], request)
    arrival = _minutes(arrival_time) if arrival_time is not None else None
    departure = _minutes(departure_time) if departure_time is not None else None

    for day in days:
        activities: list[ItineraryActivity] = []
        previous_end: int | None = None
        for activity in day.activities:
            if _is_accommodation(activity):
                notes.append(
                    f"Excluded accommodation entry '{activity.name}' on {day.date}."
                )
                continue

            reason = _invalid_reason(
                activity, day.date, request, arrival, departure, previous_end
            )
            if reason is not None:
                notes.append(
                    f"Excluded activity '{activity.name}' on {day.date}: {reason}."
                )
                continue

            activities.append(activity)
            end = _end_minutes(activity) or 0
            previous_end = end + (activity.travel_duration_minutes or 0)

        result.append(
            ItineraryDay(date=day.date, title=day.title, activities=activities)
        )

    return result, notes
