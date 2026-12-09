"""Offline tests for deterministic SerpApi flight parsing."""

import json
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from travel_agent.flights import (
    STATUS_AVAILABLE,
    STATUS_FAILED,
    STATUS_NO_RESULTS,
    STATUS_NOT_CALLED,
    extract_flights,
)

TOOL = "travel-search_search_flights"

_UNSET = object()


def _leg(
    airline: str = "LOT",
    flight_number: str = "LO 123",
    dep: str = "WAW",
    arr: str = "LHR",
    dep_time: str = "2026-12-15 08:00",
    arr_time: str = "2026-12-15 11:00",
    duration: int = 180,
) -> dict[str, Any]:
    return {
        "departure_airport": {"id": dep, "time": dep_time},
        "arrival_airport": {"id": arr, "time": arr_time},
        "airline": airline,
        "flight_number": flight_number,
        "duration": duration,
    }


def _option(
    *,
    legs: list[dict[str, Any]] | None = None,
    price: Any = 500,
    return_option: dict[str, Any] | None = None,
    departure_token: str | None = "token-1",
) -> dict[str, Any]:
    option: dict[str, Any] = {
        "flights": legs if legs is not None else [_leg()],
        "total_duration": 180,
        "price": price,
    }
    if departure_token is not None:
        option["departure_token"] = departure_token
    if return_option is not None:
        option["return_option"] = return_option
    return option


def _payload(
    options: list[dict[str, Any]],
    *,
    return_status: str | None = None,
    currency: str | None = "PLN",
    confirmed: Any = _UNSET,
    other: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"best_flights": options, "other_flights": other or []}
    if return_status is not None:
        payload["return_status"] = return_status
    if currency is not None:
        payload["requested_currency"] = currency
    resolved = currency if confirmed is _UNSET else confirmed
    if resolved is not None:
        payload["confirmed_currency"] = resolved
    return payload


def _messages(payload: Any) -> list[Any]:
    return [
        AIMessage(
            content="",
            tool_calls=[{"name": TOOL, "args": {}, "id": "f1", "type": "tool_call"}],
        ),
        ToolMessage(
            content=[{"type": "text", "text": json.dumps(payload)}],
            tool_call_id="f1",
            name=TOOL,
        ),
    ]


def test_round_trip_parses_both_directions() -> None:
    return_leg = _leg(
        flight_number="LO 124",
        dep="LHR",
        arr="WAW",
        dep_time="2026-12-17 17:00",
        arr_time="2026-12-17 20:00",
    )
    payload = _payload(
        [_option(return_option={"flights": [return_leg]})],
        return_status="available",
    )

    extraction = extract_flights(_messages(payload), "PLN")

    assert extraction.status == STATUS_AVAILABLE
    flight = extraction.flights[0]
    assert flight.departure_airport == "WAW"
    assert flight.arrival_airport == "LHR"
    assert flight.has_return is True
    assert flight.return_departure_airport == "LHR"
    assert flight.return_arrival_airport == "WAW"
    assert flight.return_flight_number == "LO 124"
    assert flight.return_departure_at.hour == 17
    assert flight.stops == 0
    assert str(flight.price) == "500"
    assert flight.currency == "PLN"


def test_missing_return_round_trip_yields_no_complete_option() -> None:
    extraction = extract_flights(
        _messages(_payload([_option()], return_status="missing_token")), "PLN"
    )

    assert extraction.status == STATUS_NO_RESULTS
    assert extraction.flights == []
    assert any("outbound-only" in note for note in extraction.notes)


def test_connecting_and_direct_itineraries() -> None:
    connecting_legs = [
        _leg(flight_number="LO 1", dep="WAW", arr="FRA", duration=90),
        _leg(
            flight_number="LO 2",
            dep="FRA",
            arr="LHR",
            dep_time="2026-12-15 12:00",
            arr_time="2026-12-15 14:00",
            duration=120,
        ),
    ]
    return_direct = _leg(
        flight_number="LO 3",
        dep="LHR",
        arr="WAW",
        dep_time="2026-12-17 17:00",
        arr_time="2026-12-17 20:00",
    )
    payload = _payload(
        [
            _option(
                legs=connecting_legs,
                return_option={"flights": [return_direct]},
            )
        ],
        return_status="available",
    )

    flight = extract_flights(_messages(payload), "PLN").flights[0]

    assert flight.stops == 1
    assert flight.return_stops == 0
    assert flight.departure_airport == "WAW"
    assert flight.arrival_airport == "LHR"


def test_itinerary_segments_are_preserved_in_order() -> None:
    connecting_legs = [
        _leg(airline="LOT", flight_number="LO 1", dep="WAW", arr="FRA", duration=90),
        _leg(
            airline="Lufthansa",
            flight_number="LH 2",
            dep="FRA",
            arr="LHR",
            dep_time="2026-12-15 12:00",
            arr_time="2026-12-15 14:00",
            duration=120,
        ),
    ]
    return_legs = [
        _leg(
            airline="Lufthansa",
            flight_number="LH 3",
            dep="LHR",
            arr="FRA",
            dep_time="2026-12-17 15:00",
            arr_time="2026-12-17 17:00",
            duration=120,
        ),
        _leg(
            airline="LOT",
            flight_number="LO 4",
            dep="FRA",
            arr="WAW",
            dep_time="2026-12-17 18:00",
            arr_time="2026-12-17 20:00",
            duration=120,
        ),
    ]
    payload = _payload(
        [_option(legs=connecting_legs, return_option={"flights": return_legs})],
        return_status="available",
    )

    flight = extract_flights(_messages(payload), "PLN").flights[0]

    assert [segment.departure_airport for segment in flight.segments] == ["WAW", "FRA"]
    assert [segment.arrival_airport for segment in flight.segments] == ["FRA", "LHR"]
    assert [segment.duration_minutes for segment in flight.segments] == [90, 120]
    assert flight.segments[1].airline == "Lufthansa"
    assert flight.segments[1].flight_number == "LH 2"
    assert [segment.departure_airport for segment in flight.return_segments] == [
        "LHR",
        "FRA",
    ]
    assert [segment.arrival_airport for segment in flight.return_segments] == [
        "FRA",
        "WAW",
    ]


def test_direct_direction_has_no_segments() -> None:
    """Direct (single-leg) directions carry no segment details to duplicate."""
    payload = _payload(
        [
            _option(
                legs=[_leg(dep="WAW", arr="LHR")],
                return_option={"flights": [_leg(dep="LHR", arr="WAW")]},
            )
        ],
        return_status="available",
    )

    flight = extract_flights(_messages(payload), "PLN").flights[0]

    assert flight.stops == 0
    assert flight.return_stops == 0
    assert flight.segments == []
    assert flight.return_segments == []


def test_itinerary_segment_tolerates_missing_fields() -> None:
    legs = [
        _leg(flight_number="LO 1", dep="WAW", arr="FRA"),
        {"departure_airport": {"id": "FRA"}, "arrival_airport": {"id": "MUC"}},
        _leg(
            flight_number="LO 3",
            dep="MUC",
            arr="LHR",
            dep_time="2026-12-15 14:00",
            arr_time="2026-12-15 16:00",
        ),
    ]
    payload = _payload([_option(legs=legs)], return_status="one_way")

    flight = extract_flights(_messages(payload), "PLN").flights[0]

    assert flight.stops == 2
    assert [segment.departure_airport for segment in flight.segments] == [
        "WAW",
        "FRA",
        "MUC",
    ]
    middle = flight.segments[1]
    assert middle.arrival_airport == "MUC"
    assert middle.airline is None
    assert middle.flight_number is None
    assert middle.departure_at is None
    assert middle.duration_minutes is None


def test_one_way_result() -> None:
    payload = _payload([_option()], return_status="one_way")

    extraction = extract_flights(_messages(payload), "EUR")

    assert extraction.status == STATUS_AVAILABLE
    assert extraction.flights[0].has_return is False


def test_empty_results() -> None:
    payload = _payload([], return_status="available")

    extraction = extract_flights(_messages(payload), "PLN")

    assert extraction.status == STATUS_NO_RESULTS
    assert extraction.flights == []


def test_malformed_payload_is_failed_not_empty() -> None:
    extraction = extract_flights(_messages({"best_flights": "nope"}), "PLN")

    assert extraction.status == STATUS_FAILED
    assert extraction.flights == []


def test_mixed_valid_and_invalid_options_keeps_valid() -> None:
    invalid = {"flights": "nope", "price": 400}
    payload = _payload([invalid, _option()])

    extraction = extract_flights(_messages(payload), "PLN")

    assert extraction.status == STATUS_AVAILABLE
    assert len(extraction.flights) == 1
    assert extraction.flights[0].airline == "LOT"


def test_duplicate_options_are_removed() -> None:
    option = _option()
    payload = _payload([option])
    payload["other_flights"] = [json.loads(json.dumps(option))]

    extraction = extract_flights(_messages(payload), "PLN")

    assert len(extraction.flights) == 1


def test_currency_confirmed_by_provider_is_used() -> None:
    extraction = extract_flights(
        _messages(_payload([_option()], currency="PLN", confirmed="PLN")), "EUR"
    )

    assert extraction.flights[0].currency == "PLN"


def test_currency_unknown_when_provider_does_not_confirm() -> None:
    extraction = extract_flights(
        _messages(_payload([_option()], confirmed=None)), "EUR"
    )

    assert extraction.flights[0].currency is None


def test_currency_mismatch_between_request_and_provider_is_unknown() -> None:
    extraction = extract_flights(
        _messages(_payload([_option()], currency="PLN", confirmed="EUR")), "PLN"
    )

    assert extraction.flights[0].currency is None


def test_unsupported_confirmed_currency_is_unknown() -> None:
    extraction = extract_flights(
        _messages(_payload([_option()], currency=None, confirmed="XYZ")), "EUR"
    )

    assert extraction.flights[0].currency is None


def test_no_flight_tool_message_is_not_called() -> None:
    assert extract_flights([], "PLN").status == STATUS_NOT_CALLED


def test_continuation_failure_adds_note() -> None:
    extraction = extract_flights(
        _messages(_payload([_option()], return_status="failed")), "PLN"
    )

    assert any("could not be retrieved" in note for note in extraction.notes)


def _return_option() -> dict[str, Any]:
    return {
        "flights": [
            _leg(
                airline="LOT",
                flight_number="LO 9",
                dep="LHR",
                arr="WAW",
                dep_time="2026-12-17 17:00",
                arr_time="2026-12-17 20:00",
                duration=180,
            )
        ]
    }


def test_top_level_return_option_is_attached() -> None:
    payload = _payload([_option()], return_status="available")
    payload["return_option"] = _return_option()

    extraction = extract_flights(_messages(payload), "PLN")

    flight = extraction.flights[0]
    assert flight.has_return is True
    assert flight.return_airline == "LOT"
    assert flight.return_flight_number == "LO 9"
    assert flight.return_departure_airport == "LHR"
    assert flight.return_arrival_airport == "WAW"
    assert flight.return_departure_at.hour == 17
    assert flight.return_arrival_at.hour == 20
    assert flight.return_duration_minutes == 180
    assert flight.return_stops == 0


def test_round_trip_keeps_only_the_option_that_has_the_return() -> None:
    first = _option(departure_token="token-1")
    second = _option(
        legs=[
            _leg(
                flight_number="LO 200",
                dep_time="2026-12-15 12:00",
                arr_time="2026-12-15 15:00",
            )
        ],
        departure_token="token-2",
    )
    payload = _payload([first, second], return_status="available")
    payload["return_option"] = _return_option()

    flights = extract_flights(_messages(payload), "PLN").flights

    assert len(flights) == 1
    assert flights[0].flight_number == "LO 123"
    assert flights[0].has_return is True


def _return_from(
    number: str, dep_time: str = "2026-12-17 17:00", price: Any = None
) -> dict[str, Any]:
    option: dict[str, Any] = {
        "flights": [
            _leg(
                flight_number=number,
                dep="LHR",
                arr="WAW",
                dep_time=dep_time,
                arr_time="2026-12-17 20:00",
            )
        ]
    }
    if price is not None:
        option["price"] = price
    return option


def test_round_trip_with_multiple_return_pairs_is_kept() -> None:
    payload = _payload(
        [
            _option(
                legs=[_leg(flight_number="LO 1")],
                departure_token="token-1",
                return_option=_return_from("LO 11"),
            ),
            _option(
                legs=[_leg(flight_number="LO 2")],
                departure_token="token-2",
                return_option=_return_from("LO 22", dep_time="2026-12-17 18:00"),
            ),
        ],
        return_status="available",
    )

    flights = extract_flights(_messages(payload), "PLN").flights

    assert [flight.flight_number for flight in flights] == ["LO 1", "LO 2"]
    assert all(flight.has_return for flight in flights)
    assert [flight.return_flight_number for flight in flights] == ["LO 11", "LO 22"]


def test_multiple_top_level_return_options_become_multiple_round_trips() -> None:
    payload = _payload([_option(departure_token="token-1")], return_status="available")
    payload["return_options"] = [
        _return_from("LO 11", price=520),
        _return_from("LO 22", dep_time="2026-12-17 19:00", price=610),
    ]

    flights = extract_flights(_messages(payload), "PLN").flights

    assert len(flights) == 2
    # Every option keeps the same (only) outbound but its own return leg.
    assert {flight.flight_number for flight in flights} == {"LO 123"}
    assert {flight.return_flight_number for flight in flights} == {"LO 11", "LO 22"}
    assert all(flight.has_return for flight in flights)
    # The full round-trip price comes from each return option.
    assert sorted(str(flight.price) for flight in flights) == ["520", "610"]


def test_duplicate_top_level_return_options_are_deduplicated() -> None:
    payload = _payload([_option(departure_token="token-1")], return_status="available")
    payload["return_options"] = [
        _return_from("LO 11", price=520),
        _return_from("LO 11", price=520),
    ]

    flights = extract_flights(_messages(payload), "PLN").flights

    assert len(flights) == 1
    assert flights[0].return_flight_number == "LO 11"


def test_return_option_without_price_falls_back_to_outbound_price() -> None:
    payload = _payload(
        [_option(price=700, departure_token="token-1")], return_status="available"
    )
    payload["return_options"] = [_return_from("LO 11")]

    flights = extract_flights(_messages(payload), "PLN").flights

    assert len(flights) == 1
    assert str(flights[0].price) == "700"


def test_round_trip_drops_options_without_a_return() -> None:
    payload = _payload(
        [
            _option(departure_token="token-1", return_option=_return_from("LO 11")),
            _option(departure_token="token-2"),
        ],
        return_status="available",
    )

    flights = extract_flights(_messages(payload), "PLN").flights

    assert len(flights) == 1
    assert flights[0].return_flight_number == "LO 11"


def test_selection_prefers_best_flights_before_other_flights() -> None:
    best_without_token = _option(departure_token=None)
    other_with_token = _option(
        legs=[
            _leg(
                flight_number="LO 300",
                dep_time="2026-12-15 12:00",
                arr_time="2026-12-15 15:00",
            )
        ],
        departure_token="token-other",
    )
    payload = _payload([best_without_token], other=[other_with_token])
    payload["return_status"] = "available"
    payload["return_option"] = _return_option()

    flights = extract_flights(_messages(payload), "PLN").flights

    assert len(flights) == 1
    assert flights[0].flight_number == "LO 300"
    assert flights[0].has_return is True


def test_no_valid_token_means_no_complete_option() -> None:
    payload = _payload([_option(departure_token=None)], return_status="missing_token")
    payload["return_option"] = _return_option()

    extraction = extract_flights(_messages(payload), "PLN")

    assert extraction.flights == []
    assert extraction.status == STATUS_NO_RESULTS


def test_extraction_does_not_mutate_payload() -> None:
    payload = _payload([_option()], return_status="available")
    payload["return_option"] = _return_option()
    original_option = payload["best_flights"][0]
    assert "return_option" not in original_option

    extract_flights(_messages(payload), "PLN")

    assert "return_option" not in original_option


def test_return_status_is_preserved() -> None:
    payload = _payload([_option()], return_status="empty")
    payload["return_option"] = _return_option()

    extraction = extract_flights(_messages(payload), "PLN")

    assert extraction.return_status == "empty"


def test_missing_top_level_return_option_yields_no_complete_option() -> None:
    payload = _payload([_option()], return_status="empty")

    extraction = extract_flights(_messages(payload), "PLN")

    assert extraction.flights == []
    assert extraction.status == STATUS_NO_RESULTS
