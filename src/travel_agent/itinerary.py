"""Deterministic itinerary validation for the Itinerary Agent.

Pure-Python checks applied to the LLM's structured output. ``validate_itinerary``
keeps activities but reports correctable issues (missing/malformed times,
overlaps, flight-time violations, restaurant meal scheduling, conservative
arrival/departure days when flight times are unknown) so the bounded correction
loop can repair them; ``finalize_itinerary`` drops anything still invalid
afterwards. No API or LLM calls.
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

# When the arrival time is unknown we cannot assume a morning arrival, so the
# single activity allowed on the arrival day must start in the afternoon.
UNKNOWN_ARRIVAL_EARLIEST_MINUTES = 14 * 60

# Soft scheduling diagnostic: a gap larger than the pace-dependent limit between
# two consecutive non-meal activities is reported so the correction loop can
# retime them. It never drops an activity in finalization, and meal stops/breaks
# are excluded because idle time around meals is expected.
_MAX_GAP_MINUTES_BY_PACE = {"relaxed": 240, "moderate": 180, "packed": 150}
_DEFAULT_MAX_GAP_MINUTES = 180

# Title used for a trip date with no usable activities. It is deliberately
# neutral so an empty day is never presented as an intentionally planned
# "free"/"exploration" day.
NO_ACTIVITIES_TITLE = "No activities planned"

# Default meal windows (minutes since midnight). These are scheduling guidance
# for restaurants, not opening hours — a restaurant is never assumed to be open.
_MEAL_WINDOWS = {
    "breakfast": (7 * 60, 10 * 60),
    "lunch": (12 * 60, 15 * 60),
    "dinner": (18 * 60, 21 * 60),
}


def _is_accommodation(activity: ItineraryActivity) -> bool:
    text = f"{activity.name} {activity.category}".lower()
    return any(word in text for word in _ACCOMMODATION_WORDS)


def _is_restaurant(activity: ItineraryActivity) -> bool:
    """Return True when the activity is a meal venue (any ``catering`` category)."""
    return activity.category.lower().startswith("catering")


def _meal_invalid_reason(
    activity: ItineraryActivity, used_meals: set[str]
) -> str | None:
    """Return why a restaurant's meal scheduling is invalid, or ``None``.

    Restaurants are meal stops: each must declare a meal period, a day may
    contain at most one restaurant per meal period, and the meal should fall in
    its default window. Windows are scheduling guidance, not opening hours, so
    the message never claims a restaurant is open or closed. Non-restaurant
    activities are unaffected.
    """
    if not _is_restaurant(activity):
        return None
    if activity.meal_period is None:
        return "is a restaurant without a meal period (breakfast, lunch or dinner)"
    if activity.meal_period in used_meals:
        return (
            f"duplicates the {activity.meal_period} meal already scheduled on this day"
        )
    window = _MEAL_WINDOWS.get(activity.meal_period)
    start = _start_minutes(activity)
    if (
        window is not None
        and start is not None
        and not (window[0] <= start < window[1])
    ):
        return (
            f"is a {activity.meal_period} restaurant scheduled outside its window "
            f"({_format_minutes(window[0])}-{_format_minutes(window[1])})"
        )
    return None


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
    """Return ``(arrival_time, departure_time)`` from known flight timestamps.

    The arrival time comes from the outbound leg arriving on the trip's
    departure date. The departure time prefers a round trip's actual return
    departure (``return_departure_at``) on the return date, falling back to the
    option's own ``departure_at`` for one-way flights and other supported cases.
    """
    arrival: time | None = None
    departure: time | None = None
    for option in flights:
        if option.arrival_at.date() == request.departure_date:
            moment = option.arrival_at.time()
            if arrival is None or moment < arrival:
                arrival = moment

        departure_candidates: list[time] = []
        if option.departure_at.date() == request.return_date:
            departure_candidates.append(option.departure_at.time())
        if (
            option.return_departure_at is not None
            and option.return_departure_at.date() == request.return_date
        ):
            departure_candidates.append(option.return_departure_at.time())
        for moment in departure_candidates:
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
    previous_name: str | None = None,
) -> str | None:
    """Return why the activity is invalid, or ``None`` when it is valid.

    Times are compared as unbounded minutes since midnight so that buffers and
    travel time crossing midnight are handled correctly. A plain temporal overlap
    (this activity starts before the previous one ends) is always invalid. A
    walking transfer only extends that window when its duration is *known*; an
    unknown duration is never treated as zero — it cannot make the schedule
    invalid, and is reported separately by :func:`_unknown_transfer_warning`.
    """
    start = _start_minutes(activity)
    end = _end_minutes(activity)
    if start is None or end is None:
        return "has no valid start and end time"
    if end <= start:
        return "ends before it starts"
    travel = activity.travel_duration_minutes
    if previous_end is not None:
        if start < previous_end:
            if previous_name is not None:
                return f"overlaps the previous activity '{previous_name}'"
            return "overlaps the previous activity"
        if travel is not None and start < previous_end + travel:
            if previous_name is not None and travel > 0:
                return (
                    f"overlaps because it needs {travel} min to walk from "
                    f"'{previous_name}' before it starts"
                )
            if previous_name is not None:
                return f"overlaps the previous activity '{previous_name}'"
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


def _conservative_time_reason(
    activity: ItineraryActivity,
    day: date,
    request: TravelRequest,
    start: int | None,
    arrival_known: bool,
    departure_known: bool,
    position: int,
) -> str | None:
    """Return a conservative arrival/departure issue for unknown flight times.

    When a relevant flight time is unknown we cannot assume a morning arrival
    or a late departure: the arrival day allows at most one activity that starts
    later in the day, and the departure day is kept free. Known times are
    handled by :func:`_invalid_reason` via the arrival/departure buffers instead.
    """
    if day == request.return_date and not departure_known:
        return (
            "is scheduled on the return day, which is kept free because the "
            "departure time is unknown"
        )
    if day == request.departure_date and not arrival_known:
        if position > 0:
            return (
                "is an extra activity; the arrival day allows at most one "
                "activity when the arrival time is unknown"
            )
        if start is not None and start < UNKNOWN_ARRIVAL_EARLIEST_MINUTES:
            return (
                "starts before "
                f"{_format_minutes(UNKNOWN_ARRIVAL_EARLIEST_MINUTES)}; the "
                "arrival day allows only a later activity when the arrival time "
                "is unknown"
            )
    return None


def _max_gap_minutes(request: TravelRequest) -> int:
    return _MAX_GAP_MINUTES_BY_PACE.get(request.travel_pace, _DEFAULT_MAX_GAP_MINUTES)


def _gap_warning(
    previous: ItineraryActivity | None,
    activity: ItineraryActivity,
    max_gap: int,
) -> str | None:
    """Return a soft warning when a large unexplained gap precedes ``activity``.

    The gap is the time between the previous activity's end and this activity's
    start, minus the walking travel time needed to reach it. Gaps adjacent to a
    meal stop are treated as meal/rest time and never flagged; neither the first
    activity of a day nor activities without valid times are checked.
    """
    if previous is None:
        return None
    if _is_restaurant(previous) or _is_restaurant(activity):
        return None
    previous_end = _end_minutes(previous)
    start = _start_minutes(activity)
    if previous_end is None or start is None:
        return None
    travel = activity.travel_duration_minutes or 0
    gap = start - previous_end - travel
    if gap > max_gap:
        return f"leaves a {gap}-minute gap after the previous activity"
    return None


def _unknown_transfer_warning(
    previous: ItineraryActivity | None,
    activity: ItineraryActivity,
    day: date,
) -> str | None:
    """Warn when a walking transfer between two located activities is unknown.

    Routing is skipped when coordinates are unverified (or ORS data is missing),
    so ``travel_duration_minutes`` stays ``None``. The duration is not treated as
    zero: the schedule is not rejected, but the unverified transfer is reported
    so it is not silently accepted. Pairs without coordinates for either
    endpoint are not reported, since no walking transfer is assumed.
    """
    if previous is None or activity.travel_duration_minutes is not None:
        return None
    if (
        previous.latitude is None
        or previous.longitude is None
        or activity.latitude is None
        or activity.longitude is None
    ):
        return None
    if previous.coordinates_verified and activity.coordinates_verified:
        reason = "route data unavailable"
    else:
        reason = "unverified coordinates"
    return (
        f"Activity '{activity.name}' on {day}: the walking transfer from "
        f"'{previous.name}' could not be verified ({reason}); its duration is "
        "unknown."
    )


def _flight_notes(flights: list[FlightOption], request: TravelRequest) -> list[str]:
    """Note when flight information is unavailable for the arrival/departure days.

    Three states are distinguished: no flight options at all, options present
    but the relevant timestamp missing, and a known timestamp (which yields no
    note here and is enforced via the arrival/departure buffers).
    """
    notes: list[str] = []
    if not flights:
        notes.append(
            "No flight options were found; the arrival and departure times are "
            "unknown, so the arrival and departure days are planned "
            "conservatively (a single later activity on the arrival day and a "
            "free departure day)."
        )
        return notes

    arrival_time, departure_time = _flight_constraints(flights, request)
    if arrival_time is None:
        notes.append(
            "Flight options exist but no outbound arrival time is known; the "
            "arrival day is planned conservatively with at most one later "
            "activity."
        )
    if departure_time is None:
        notes.append(
            "Flight options exist but no return departure time is known; the "
            "return day is kept free of activities."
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
    arrival_known = arrival_time is not None
    departure_known = departure_time is not None
    notes.extend(_flight_notes(resolved_flights, request))
    arrival = _minutes(arrival_time) if arrival_known else None
    departure = _minutes(departure_time) if departure_known else None

    by_date: dict[date, ItineraryDay] = {}
    for day in days:
        if day.date not in allowed:
            notes.append(f"Dropped itinerary day {day.date} outside the trip dates.")
            continue
        existing = by_date.get(day.date)
        if existing is None:
            by_date[day.date] = day
            continue
        # Keep exactly one day per trip date; prefer the richer day so activities
        # are not silently lost to a duplicate.
        notes.append(
            f"Dropped a duplicate itinerary day for {day.date}; every trip date "
            "appears once."
        )
        if len(day.activities) > len(existing.activities):
            by_date[day.date] = day

    result: list[ItineraryDay] = []
    max_gap = _max_gap_minutes(request)
    for trip_date in trip_dates:
        planned = by_date.get(trip_date)
        if planned is None:
            notes.append(f"No activities were planned for {trip_date}.")
            result.append(
                ItineraryDay(date=trip_date, title=NO_ACTIVITIES_TITLE, activities=[])
            )
            continue

        activities: list[ItineraryActivity] = []
        previous_end: int | None = None
        previous_activity: ItineraryActivity | None = None
        used_meals: set[str] = set()
        position = 0
        for activity in planned.activities:
            if _is_accommodation(activity):
                notes.append(
                    f"Removed accommodation entry '{activity.name}' from {trip_date}."
                )
                continue

            reason = _invalid_reason(
                activity,
                trip_date,
                request,
                arrival,
                departure,
                previous_end,
                previous_activity.name if previous_activity is not None else None,
            )
            if reason is None:
                reason = _meal_invalid_reason(activity, used_meals)
            if reason is None:
                reason = _conservative_time_reason(
                    activity,
                    trip_date,
                    request,
                    _start_minutes(activity),
                    arrival_known,
                    departure_known,
                    position,
                )
            position += 1
            if reason is not None:
                issues.append(f"Activity '{activity.name}' on {trip_date} {reason}.")
                activities.append(activity)
                continue

            # Soft scheduling warning: reported for correction, never dropped.
            gap = _gap_warning(previous_activity, activity, max_gap)
            if gap is not None:
                issues.append(f"Activity '{activity.name}' on {trip_date} {gap}.")

            # Diagnostic note (not an issue): an unknown transfer is not treated
            # as zero and does not invalidate the activity.
            transfer_warning = _unknown_transfer_warning(
                previous_activity, activity, trip_date
            )
            if transfer_warning is not None:
                notes.append(transfer_warning)

            activities.append(activity)
            end = _end_minutes(activity) or 0
            previous_end = end
            previous_activity = activity
            if _is_restaurant(activity) and activity.meal_period is not None:
                used_meals.add(activity.meal_period)

        if activities:
            result.append(
                ItineraryDay(
                    date=planned.date, title=planned.title, activities=activities
                )
            )
        else:
            # No usable activities: keep the date but never present it as an
            # intentionally planned free day.
            if planned.activities:
                notes.append(f"No usable activities remain for {trip_date}.")
            else:
                notes.append(f"No activities were planned for {trip_date}.")
            result.append(
                ItineraryDay(
                    date=planned.date, title=NO_ACTIVITIES_TITLE, activities=[]
                )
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
    arrival_known = arrival_time is not None
    departure_known = departure_time is not None
    arrival = _minutes(arrival_time) if arrival_known else None
    departure = _minutes(departure_time) if departure_known else None

    for day in days:
        activities: list[ItineraryActivity] = []
        previous_end: int | None = None
        previous_activity: ItineraryActivity | None = None
        used_meals: set[str] = set()
        position = 0
        for activity in day.activities:
            if _is_accommodation(activity):
                notes.append(
                    f"Excluded accommodation entry '{activity.name}' on {day.date}."
                )
                continue

            reason = _invalid_reason(
                activity,
                day.date,
                request,
                arrival,
                departure,
                previous_end,
                previous_activity.name if previous_activity is not None else None,
            )
            if reason is None:
                reason = _meal_invalid_reason(activity, used_meals)
            if reason is None:
                reason = _conservative_time_reason(
                    activity,
                    day.date,
                    request,
                    _start_minutes(activity),
                    arrival_known,
                    departure_known,
                    position,
                )
            position += 1
            if reason is not None:
                notes.append(
                    f"Excluded activity '{activity.name}' on {day.date}: {reason}."
                )
                continue

            activities.append(activity)
            end = _end_minutes(activity) or 0
            previous_end = end
            previous_activity = activity
            if _is_restaurant(activity) and activity.meal_period is not None:
                used_meals.add(activity.meal_period)

        if day.activities and not activities:
            notes.append(f"No activities remain for {day.date} after validation.")
        result.append(
            ItineraryDay(
                date=day.date,
                title=day.title if activities else NO_ACTIVITIES_TITLE,
                activities=activities,
            )
        )

    return result, notes
