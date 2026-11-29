"""Tests for the TravelRequest schema."""

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from travel_agent.schemas import TravelRequest


def base_kwargs() -> dict[str, Any]:
    return {
        "origin": "Warsaw, Poland",
        "destination": "Lisbon, Portugal",
        "departure_date": date(2026, 6, 1),
        "return_date": date(2026, 6, 10),
        "adults": 2,
    }


def test_valid_request_with_required_fields_only() -> None:
    request = TravelRequest(**base_kwargs())

    assert request.origin == "Warsaw, Poland"
    assert request.destination == "Lisbon, Portugal"
    assert request.children_ages == []
    assert request.total_budget is None
    assert request.currency == "EUR"
    assert request.interests == []
    assert request.travel_pace == "moderate"
    assert request.hotel_preferences == []
    assert request.transport_preferences == []
    assert request.additional_notes is None


def test_valid_request_with_all_optional_fields() -> None:
    request = TravelRequest(
        **base_kwargs(),
        children_ages=[5, 12],
        total_budget=2500.0,
        currency="USD",
        interests=["museums", "food"],
        travel_pace="packed",
        hotel_preferences=["central", "quiet"],
        transport_preferences=["train"],
        additional_notes="Window seats please.",
    )

    assert request.children_ages == [5, 12]
    assert request.total_budget == 2500.0
    assert request.currency == "USD"
    assert request.interests == ["museums", "food"]
    assert request.travel_pace == "packed"
    assert request.hotel_preferences == ["central", "quiet"]
    assert request.transport_preferences == ["train"]
    assert request.additional_notes == "Window seats please."


@pytest.mark.parametrize(
    "field",
    ["origin", "destination", "departure_date", "return_date", "adults"],
)
def test_missing_required_fields(field: str) -> None:
    kwargs = base_kwargs()
    del kwargs[field]

    with pytest.raises(ValidationError):
        TravelRequest(**kwargs)


@pytest.mark.parametrize("value", ["", "   ", "\t\n"])
def test_empty_origin_or_destination(value: str) -> None:
    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), "origin": value})

    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), "destination": value})


def test_identical_origin_and_destination() -> None:
    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), "destination": "Warsaw, Poland"})


@pytest.mark.parametrize(
    ("departure", "return_"),
    [
        (date(2026, 6, 10), date(2026, 6, 1)),
        (date(2026, 6, 1), date(2026, 6, 1)),
    ],
)
def test_invalid_date_order(departure: date, return_: date) -> None:
    with pytest.raises(ValidationError):
        TravelRequest(
            **{**base_kwargs(), "departure_date": departure, "return_date": return_}
        )


@pytest.mark.parametrize("adults", [0, -1])
def test_invalid_number_of_adults(adults: int) -> None:
    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), "adults": adults})


@pytest.mark.parametrize("ages", [[-1], [18], [0, 18], [17, 20]])
def test_invalid_child_ages(ages: list[int]) -> None:
    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), "children_ages": ages})


@pytest.mark.parametrize("budget", [0, -10.0])
def test_invalid_budget(budget: float) -> None:
    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), "total_budget": budget})


@pytest.mark.parametrize("currency", ["eur", "EU", "EURO", "12A", "E1R"])
def test_invalid_currency(currency: str) -> None:
    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), "currency": currency})


def test_invalid_travel_pace() -> None:
    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), "travel_pace": "fast"})


@pytest.mark.parametrize(
    "field",
    ["interests", "hotel_preferences", "transport_preferences"],
)
def test_empty_preference_or_interest_items(field: str) -> None:
    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), field: ["valid", "  "]})
