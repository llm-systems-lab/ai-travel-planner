"""Deterministic parsing of SerpApi Google Flights tool results.

Flights are parsed from the raw provider payloads rather than model output, so
round-trip results, stops, prices and timestamps are preserved faithfully. The
Travel Search MCP tool performs the round-trip continuation request and attaches
every return option it fetched as ``return_options`` (the first also as the
legacy ``return_option``) plus a ``return_status``. Each return option is paired
with the outbound that carried its ``departure_token``, using the return option's
own price as the full round-trip cost.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from travel_agent.places import tool_message_payload
from travel_agent.schemas import (
    FlightOption,
    normalize_currency_code,
    supported_currency,
)

FLIGHT_TOOL_NAMES = ("search_flights", "travel-search_search_flights")

STATUS_NOT_CALLED = "not_called"
STATUS_FAILED = "failed"
STATUS_NO_RESULTS = "no_results"
STATUS_AVAILABLE = "available"

# ``return_status`` values that mean the search was a round trip. ``one_way``
# (and a missing status, e.g. a bare continuation response) are not round trips.
_RETURN_STATUS_ONE_WAY = "one_way"
_RETURN_STATUS_INCOMPLETE = ("missing_token", "empty", "failed")

_DATETIME_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S")

# Flight quality weights (each factor normalised to 0..1); price is excluded
# because the trip budget is applied by the combined selection step.
_FLIGHT_STOPS_WEIGHT = 2.0
_FLIGHT_DURATION_WEIGHT = 1.0


def flight_quality_scores(flights: list[FlightOption]) -> list[float]:
    """Quality score per flight, aligned with ``flights``; price is excluded.

    Fewer stops score higher, and shorter durations score higher relative to the
    other flights in the same list. Price is excluded on purpose: the budget is a
    ceiling handled by the caller, so the cheapest flight is not favoured here.
    """
    if not flights:
        return []
    durations = [flight.duration_minutes for flight in flights]
    low, high = min(durations), max(durations)
    scores: list[float] = []
    for flight in flights:
        stops_score = 1.0 / (1.0 + max(flight.stops, 0))
        if high == low:
            duration_score = 1.0
        else:
            duration_score = (high - flight.duration_minutes) / (high - low)
        scores.append(
            _FLIGHT_STOPS_WEIGHT * stops_score
            + _FLIGHT_DURATION_WEIGHT * duration_score
        )
    return scores


@dataclass(frozen=True)
class FlightExtraction:
    """Parsed flight options plus how the flight search went."""

    flights: list[FlightOption]
    status: str
    notes: list[str]
    return_status: str | None = None


def _tool_call_index(messages: list[Any]) -> dict[str, str]:
    index: dict[str, str] = {}
    for message in messages:
        for call in getattr(message, "tool_calls", None) or []:
            if not isinstance(call, dict):
                continue
            call_id = call.get("id")
            name = call.get("name")
            if isinstance(call_id, str) and isinstance(name, str):
                index[call_id] = name
    return index


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def _integer(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value < 0:
        return None
    return int(value)


def _segment(leg: Any) -> dict[str, Any] | None:
    """Parse one SerpApi flight leg into a segment, tolerating missing fields."""
    if not isinstance(leg, dict):
        return None
    departure = leg.get("departure_airport")
    arrival = leg.get("arrival_airport")
    departure = departure if isinstance(departure, dict) else {}
    arrival = arrival if isinstance(arrival, dict) else {}
    departure_id = departure.get("id")
    arrival_id = arrival.get("id")
    airline = leg.get("airline")
    flight_number = leg.get("flight_number")
    return {
        "airline": airline if isinstance(airline, str) and airline else None,
        "flight_number": (
            flight_number if isinstance(flight_number, str) and flight_number else None
        ),
        "departure_airport": (
            departure_id if isinstance(departure_id, str) and departure_id else None
        ),
        "arrival_airport": (
            arrival_id if isinstance(arrival_id, str) and arrival_id else None
        ),
        "departure_at": _parse_datetime(departure.get("time")),
        "arrival_at": _parse_datetime(arrival.get("time")),
        "duration_minutes": _integer(leg.get("duration")),
    }


def _direction(option: Any) -> dict[str, Any] | None:
    """Parse one direction (outbound or return) from a SerpApi option."""
    if not isinstance(option, dict):
        return None
    legs = option.get("flights")
    if not isinstance(legs, list) or not legs:
        return None
    first, last = legs[0], legs[-1]
    if not isinstance(first, dict) or not isinstance(last, dict):
        return None

    departure_airport = first.get("departure_airport")
    arrival_airport = last.get("arrival_airport")
    if not isinstance(departure_airport, dict) or not isinstance(arrival_airport, dict):
        return None

    departure_id = departure_airport.get("id")
    arrival_id = arrival_airport.get("id")
    airline = first.get("airline")
    departure_at = _parse_datetime(departure_airport.get("time"))
    arrival_at = _parse_datetime(arrival_airport.get("time"))
    if (
        not isinstance(departure_id, str)
        or not departure_id
        or not isinstance(arrival_id, str)
        or not arrival_id
        or not isinstance(airline, str)
        or not airline
        or departure_at is None
        or arrival_at is None
    ):
        return None

    duration = _integer(option.get("total_duration"))
    if duration is None:
        leg_durations = [_integer(leg.get("duration")) for leg in legs]
        if leg_durations and all(value is not None for value in leg_durations):
            duration = sum(value for value in leg_durations if value is not None)
        elif arrival_at > departure_at:
            duration = int((arrival_at - departure_at).total_seconds() // 60)
    if duration is None:
        return None

    flight_number = first.get("flight_number")
    # Only a connecting itinerary has intermediate segments worth showing; a
    # direct (single-leg) direction would just repeat the summary.
    segments = (
        [segment for segment in (_segment(leg) for leg in legs) if segment is not None]
        if len(legs) > 1
        else []
    )
    return {
        "airline": airline,
        "flight_number": flight_number if isinstance(flight_number, str) else None,
        "departure_airport": departure_id,
        "arrival_airport": arrival_id,
        "departure_at": departure_at,
        "arrival_at": arrival_at,
        "duration_minutes": duration,
        "stops": max(len(legs) - 1, 0),
        "segments": segments,
    }


def _build_option(
    option: Any, currency: str | None, *, price: int | float | None = None
) -> FlightOption | None:
    outbound = _direction(option)
    if outbound is None or not isinstance(option, dict):
        return None

    raw_price = price if price is not None else option.get("price")
    if (
        isinstance(raw_price, bool)
        or not isinstance(raw_price, (int, float))
        or raw_price < 0
    ):
        return None

    return_option = option.get("return_option")
    return_leg = _direction(return_option) if isinstance(return_option, dict) else None

    try:
        return FlightOption(
            airline=outbound["airline"],
            flight_number=outbound["flight_number"],
            departure_airport=outbound["departure_airport"],
            arrival_airport=outbound["arrival_airport"],
            departure_at=outbound["departure_at"],
            arrival_at=outbound["arrival_at"],
            duration_minutes=outbound["duration_minutes"],
            stops=outbound["stops"],
            price=Decimal(str(raw_price)),
            currency=currency,
            segments=outbound["segments"],
            return_airline=return_leg["airline"] if return_leg else None,
            return_flight_number=return_leg["flight_number"] if return_leg else None,
            return_departure_airport=(
                return_leg["departure_airport"] if return_leg else None
            ),
            return_arrival_airport=return_leg["arrival_airport"]
            if return_leg
            else None,
            return_departure_at=return_leg["departure_at"] if return_leg else None,
            return_arrival_at=return_leg["arrival_at"] if return_leg else None,
            return_duration_minutes=(
                return_leg["duration_minutes"] if return_leg else None
            ),
            return_stops=return_leg["stops"] if return_leg else None,
            return_segments=return_leg["segments"] if return_leg else [],
        )
    except (ValidationError, InvalidOperation):
        return None


def _options(payload: dict[str, Any]) -> list[Any] | None:
    """Return the combined best/other options, or ``None`` when malformed."""
    best = payload.get("best_flights")
    other = payload.get("other_flights")
    if not isinstance(best, list) and not isinstance(other, list):
        return None
    options: list[Any] = []
    if isinstance(best, list):
        options.extend(best)
    if isinstance(other, list):
        options.extend(other)
    return options


def _valid_price(value: Any) -> int | float | None:
    """Return a non-negative numeric price unchanged, or ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value < 0:
        return None
    return value


def _top_level_returns(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the round-trip return options from the MCP tool payload.

    Prefers the multi-option ``return_options`` list and falls back to the legacy
    single ``return_option`` for backward compatibility.
    """
    raw = payload.get("return_options")
    if isinstance(raw, list):
        returns = [item for item in raw if isinstance(item, dict)]
        if returns:
            return returns
    single = payload.get("return_option")
    return [single] if isinstance(single, dict) else []


def _continuation_index(options: list[Any]) -> int | None:
    """Index of the option whose ``departure_token`` drove the continuation.

    Mirrors the MCP selection logic: the first option (``best_flights`` before
    ``other_flights``) carrying a non-empty string ``departure_token``.
    """
    for index, option in enumerate(options):
        if not isinstance(option, dict):
            continue
        token = option.get("departure_token")
        if isinstance(token, str) and token:
            return index
    return None


def _resolve_currency(payload: dict[str, Any], expected: str) -> str | None:
    """Return the provider-confirmed price currency, or ``None``.

    A price is only labelled with a currency when the provider confirmed it: the
    MCP tool records the provider's ``search_parameters.currency`` echo as
    ``confirmed_currency``, and only when it matches the requested currency. An
    absent or mismatched confirmation, or a code outside the supported set, is
    represented as unknown (``None``); the requested currency is never assumed.
    """
    confirmed = supported_currency(payload.get("confirmed_currency"))
    if confirmed is None:
        return None
    requested = normalize_currency_code(payload.get("requested_currency"))
    expected_code = (
        requested if requested is not None else normalize_currency_code(expected)
    )
    if expected_code is not None and confirmed != expected_code:
        return None
    return confirmed


def _dedupe_key(flight: FlightOption) -> tuple[Any, ...]:
    return (
        flight.airline,
        flight.flight_number,
        flight.departure_airport,
        flight.arrival_airport,
        flight.departure_at,
        flight.arrival_at,
        flight.return_airline,
        flight.return_departure_at,
    )


def extract_flights(messages: list[Any], fallback_currency: str) -> FlightExtraction:
    """Parse flight options from the agent's flight tool messages.

    Distinguishes a missing search (``not_called``), a genuine no-results
    response (``no_results``), a malformed/failed search (``failed``) and parsed
    options (``available``). Malformed individual options are skipped without
    discarding valid ones, and duplicate options are removed.
    """
    index = _tool_call_index(messages)
    saw_message = False
    saw_payload = False
    saw_structured = False
    no_results = False
    return_status: str | None = None
    flights: list[FlightOption] = []
    seen: set[tuple[Any, ...]] = set()

    for message in messages:
        tool_name = getattr(message, "name", None)
        tool_call_id = getattr(message, "tool_call_id", None)
        if isinstance(tool_call_id, str) and tool_call_id in index:
            tool_name = index[tool_call_id]
        if tool_name not in FLIGHT_TOOL_NAMES:
            continue

        saw_message = True
        if getattr(message, "status", None) == "error":
            saw_payload = True
            continue

        payload = tool_message_payload(message)
        if not isinstance(payload, dict):
            saw_payload = True
            continue
        saw_payload = True

        if payload.get("status") == "no_results":
            no_results = True
            continue
        if payload.get("status") == "malformed":
            continue

        options = _options(payload)
        if options is None:
            continue
        saw_structured = True

        status = payload.get("return_status")
        if isinstance(status, str):
            return_status = status
        # A round trip needs a return leg in every option it displays; whether a
        # response is a round trip is signalled by a non-``one_way`` status.
        round_trip = (
            return_status is not None and return_status != _RETURN_STATUS_ONE_WAY
        )

        currency = _resolve_currency(payload, fallback_currency)
        # The MCP tool stores the continuation result at the top level: every
        # return option it fetched for the outbound that carried the
        # departure_token. Attach each return only to that outbound so every
        # option keeps both directions and its own full round-trip price. An
        # outbound may instead carry its own single ``return_option``.
        top_level_returns = _top_level_returns(payload)
        continuation_index = (
            _continuation_index(options) if top_level_returns else None
        )
        for position, option in enumerate(options):
            if not isinstance(option, dict):
                continue
            if position == continuation_index:
                return_options = top_level_returns
            else:
                own = option.get("return_option")
                return_options = [own] if isinstance(own, dict) else []

            candidates = (
                [
                    {**option, "return_option": return_option}
                    for return_option in return_options
                ]
                if return_options
                else [option]
            )
            for candidate in candidates:
                return_option = candidate.get("return_option")
                flight = _build_option(
                    candidate,
                    currency,
                    price=(
                        _valid_price(return_option.get("price"))
                        if isinstance(return_option, dict)
                        else None
                    ),
                )
                if flight is None:
                    continue
                # Never present an outbound-only option as a complete round trip:
                # a return leg belongs only to the outbound that carried it.
                if round_trip and not flight.has_return:
                    continue
                key = _dedupe_key(flight)
                if key in seen:
                    continue
                seen.add(key)
                flights.append(flight)

    if flights:
        status = STATUS_AVAILABLE
    elif no_results or saw_structured:
        status = STATUS_NO_RESULTS
    elif (
        saw_payload
        or saw_message
        or any(name in FLIGHT_TOOL_NAMES for name in index.values())
    ):
        status = STATUS_FAILED
    else:
        status = STATUS_NOT_CALLED

    notes: list[str] = []
    if return_status == "failed":
        notes.append("Return flights could not be retrieved due to a provider error.")
    if not flights and return_status in _RETURN_STATUS_INCOMPLETE:
        notes.append(
            "No complete round-trip flight options were available; outbound-only "
            "results were not presented as round trips."
        )

    return FlightExtraction(
        flights=flights,
        status=status,
        notes=notes,
        return_status=return_status,
    )
