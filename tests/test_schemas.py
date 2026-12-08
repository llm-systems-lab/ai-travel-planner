"""Tests for the TravelRequest schema."""

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from travel_agent.schemas import (
    MAX_ADDITIONAL_NOTES_LENGTH,
    MAX_LOCATION_LENGTH,
    MAX_PREFERENCE_ITEM_LENGTH,
    MAX_PREFERENCE_ITEMS,
    STORED_PLAN_CONTEXT,
    SUPPORTED_CURRENCIES,
    DailyWeather,
    FlightOption,
    HotelOption,
    ItineraryActivity,
    ItineraryDay,
    Place,
    TravelPlan,
    TravelRequest,
    WeatherForecast,
    is_valid_telegram_chat_id,
    supported_currency,
)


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


def test_trip_longer_than_max_days_is_rejected() -> None:
    with pytest.raises(ValidationError, match="longer than"):
        TravelRequest(
            **{
                **base_kwargs(),
                "departure_date": date(2026, 1, 1),
                "return_date": date(2026, 12, 31),
            }
        )


def test_trip_at_max_days_is_accepted() -> None:
    request = TravelRequest(
        **{
            **base_kwargs(),
            "departure_date": date(2026, 1, 1),
            "return_date": date(2026, 4, 1),
        }
    )

    assert request.return_date == date(2026, 4, 1)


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


@pytest.mark.parametrize("currency", ["eur", "EU", "EURO", "12A", "E1R", "XYZ"])
def test_invalid_currency(currency: str) -> None:
    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), "currency": currency})


@pytest.mark.parametrize("currency", ["EUR", "USD", "PLN", "GBP", "JPY"])
def test_supported_currency_is_accepted(currency: str) -> None:
    request = TravelRequest(**{**base_kwargs(), "currency": currency})

    assert request.currency == currency


def test_all_currency_is_allowed_without_a_budget() -> None:
    request = TravelRequest(**{**base_kwargs(), "currency": "ALL"})

    assert request.currency == "ALL"


def test_all_currency_is_rejected_with_a_budget() -> None:
    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), "currency": "ALL", "total_budget": 1000.0})


def test_supported_currency_allowlist_matches_serpapi_documentation() -> None:
    assert len(SUPPORTED_CURRENCIES) == 71
    assert {"EUR", "USD", "GBP", "PLN", "CHF", "JPY", "ALL"} <= SUPPORTED_CURRENCIES
    # Well-formed but undocumented codes are not in the allowlist.
    assert SUPPORTED_CURRENCIES.isdisjoint({"XYZ", "NGN", "UGX", "E1R"})


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("EUR", "EUR"),
        ("eur", "EUR"),
        (" USD ", "USD"),
        ("PLN", "PLN"),
        ("XYZ", None),
        ("EU", None),
        (123, None),
        (None, None),
    ],
)
def test_supported_currency_helper(value: object, expected: str | None) -> None:
    assert supported_currency(value) == expected


def test_stored_plan_context_tolerates_legacy_currency() -> None:
    stored = valid_plan().model_dump()
    stored["request"]["currency"] = "NGN"

    # New requests reject an unsupported code.
    with pytest.raises(ValidationError):
        TravelPlan.model_validate(stored)

    # Loading a previously-persisted plan stays tolerant of legacy currencies.
    loaded = TravelPlan.model_validate(stored, context=STORED_PLAN_CONTEXT)

    assert loaded.request.currency == "NGN"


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


def test_location_fields_have_a_length_limit() -> None:
    too_long = "x" * (MAX_LOCATION_LENGTH + 1)

    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), "origin": too_long})

    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), "destination": too_long})


def test_additional_notes_has_a_length_limit() -> None:
    with pytest.raises(ValidationError):
        TravelRequest(
            **{
                **base_kwargs(),
                "additional_notes": "x" * (MAX_ADDITIONAL_NOTES_LENGTH + 1),
            }
        )


def test_interests_list_has_a_length_limit() -> None:
    with pytest.raises(ValidationError):
        TravelRequest(
            **{
                **base_kwargs(),
                "interests": ["ok"] * (MAX_PREFERENCE_ITEMS + 1),
            }
        )


@pytest.mark.parametrize(
    "field",
    ["interests", "hotel_preferences", "transport_preferences"],
)
def test_preference_items_have_a_length_limit(field: str) -> None:
    with pytest.raises(ValidationError):
        TravelRequest(
            **{**base_kwargs(), field: ["x" * (MAX_PREFERENCE_ITEM_LENGTH + 1)]}
        )


@pytest.mark.parametrize("chat_id", ["123456789", "-1001234567890", "@channel_name"])
def test_valid_telegram_chat_ids(chat_id: str) -> None:
    request = TravelRequest(**{**base_kwargs(), "telegram_chat_id": chat_id})

    assert request.telegram_chat_id == chat_id


@pytest.mark.parametrize(
    "chat_id",
    ["test-chat", "not a chat", "12345 67890", "@ab", "x" * 65, "+48123"],
)
def test_invalid_telegram_chat_ids(chat_id: str) -> None:
    with pytest.raises(ValidationError):
        TravelRequest(**{**base_kwargs(), "telegram_chat_id": chat_id})


def test_blank_telegram_chat_id_becomes_none() -> None:
    request = TravelRequest(**{**base_kwargs(), "telegram_chat_id": "   "})

    assert request.telegram_chat_id is None


@pytest.mark.parametrize("chat_id", ["123456789", "-100123", "@channel_name"])
def test_is_valid_telegram_chat_id_helper_accepts(chat_id: str) -> None:
    assert is_valid_telegram_chat_id(chat_id)


@pytest.mark.parametrize("value", ["test-chat", "", "@ab", 123, None])
def test_is_valid_telegram_chat_id_helper_rejects(value: object) -> None:
    assert not is_valid_telegram_chat_id(value)


def flight_kwargs(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "airline": "LOT",
        "departure_airport": "WAW",
        "arrival_airport": "LIS",
        "departure_at": datetime(2026, 6, 1, 8, 0),
        "arrival_at": datetime(2026, 6, 1, 11, 30),
        "duration_minutes": 210,
        "stops": 0,
        "price": Decimal("199.99"),
        "currency": "EUR",
    }
    base.update(overrides)
    return base


def hotel_kwargs(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": "Hotel Avenida",
        "currency": "EUR",
        "check_in_date": date(2026, 6, 1),
        "check_out_date": date(2026, 6, 10),
    }
    base.update(overrides)
    return base


def place_kwargs(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": "Belém Tower",
        "category": "tourism.attraction",
        "latitude": 38.6916,
        "longitude": -9.216,
    }
    base.update(overrides)
    return base


def valid_flight() -> FlightOption:
    return FlightOption(
        **flight_kwargs(
            flight_number="LO123",
            booking_url="https://example.com/flight",
        )
    )


def valid_hotel() -> HotelOption:
    return HotelOption(
        **hotel_kwargs(
            address="Avenida da Liberdade, Lisbon",
            rating=4.5,
            price_total=Decimal("900.00"),
            price_per_night=Decimal("150.00"),
            amenities=["wifi", "breakfast"],
            booking_url="https://example.com/hotel",
            latitude=38.7223,
            longitude=-9.1393,
        )
    )


def valid_place() -> Place:
    return Place(
        **place_kwargs(
            address="Lisbon, Portugal",
            description="Historic tower",
            rating=4.7,
            website="https://example.com/tower",
            estimated_visit_duration_minutes=90,
        )
    )


def valid_weather() -> WeatherForecast:
    return WeatherForecast(
        latitude=38.7223,
        longitude=-9.1393,
        timezone="Europe/Lisbon",
        forecast_available=True,
        days=[
            DailyWeather(
                date=date(2026, 6, 1),
                icon_code="A004D",
                weather_code=1,
                temperature_max=25.0,
                temperature_min=15.0,
                precipitation_probability=10.0,
                precipitation_sum=0.0,
                wind_speed_max=12.5,
            )
        ],
    )


def valid_activity() -> ItineraryActivity:
    return ItineraryActivity(
        time="09:00",
        name="Belém Tower",
        category="tourism.attraction",
        description="Visit the tower",
        location="Belém, Lisbon",
        latitude=38.6916,
        longitude=-9.216,
        duration_minutes=90,
        estimated_cost=Decimal("15.00"),
        currency="EUR",
    )


def valid_itinerary_day() -> ItineraryDay:
    return ItineraryDay(
        date=date(2026, 6, 1),
        title="Arrival and Belém",
        activities=[valid_activity()],
    )


def valid_plan() -> TravelPlan:
    return TravelPlan(
        request=TravelRequest(**base_kwargs()),
        flight_options=[valid_flight()],
        hotel_options=[valid_hotel()],
        weather=valid_weather(),
        places=[valid_place()],
        itinerary=[valid_itinerary_day()],
        estimated_total_cost=Decimal("1500.00"),
        currency="EUR",
        notes=["Book early"],
    )


def test_valid_flight_option() -> None:
    flight = valid_flight()

    assert flight.airline == "LOT"
    assert flight.flight_number == "LO123"
    assert flight.price == Decimal("199.99")
    assert flight.stops == 0
    assert flight.booking_url == "https://example.com/flight"


def test_flight_option_optional_fields_default_to_none() -> None:
    flight = FlightOption(**flight_kwargs())

    assert flight.flight_number is None
    assert flight.booking_url is None


def test_valid_hotel_option() -> None:
    hotel = valid_hotel()

    assert hotel.name == "Hotel Avenida"
    assert hotel.rating == 4.5
    assert hotel.amenities == ["wifi", "breakfast"]
    assert hotel.latitude == 38.7223


def test_hotel_option_optional_fields_default() -> None:
    hotel = HotelOption(**hotel_kwargs())

    assert hotel.address is None
    assert hotel.rating is None
    assert hotel.price_total is None
    assert hotel.price_per_night is None
    assert hotel.amenities == []
    assert hotel.booking_url is None
    assert hotel.latitude is None
    assert hotel.longitude is None


def test_valid_place() -> None:
    place = valid_place()

    assert place.name == "Belém Tower"
    assert place.category == "tourism.attraction"
    assert place.rating == 4.7


def test_place_optional_fields_default() -> None:
    place = Place(**place_kwargs())

    assert place.address is None
    assert place.description is None
    assert place.rating is None
    assert place.website is None
    assert place.estimated_visit_duration_minutes is None


def test_valid_weather_forecast() -> None:
    weather = valid_weather()

    assert weather.forecast_available is True
    assert len(weather.days) == 1
    assert weather.days[0].weather_code == 1
    assert weather.days[0].icon_code == "A004D"
    assert weather.days[0].precipitation_probability == 10.0


def test_daily_weather_optional_fields_default() -> None:
    day = DailyWeather(date=date(2026, 6, 1))

    assert day.condition is None
    assert day.icon_code is None
    assert day.weather_code is None
    assert day.temperature_max is None
    assert day.temperature_min is None
    assert day.precipitation_probability is None
    assert day.precipitation_sum is None
    assert day.wind_speed_max is None


def test_valid_itinerary_day() -> None:
    day = valid_itinerary_day()

    assert day.title == "Arrival and Belém"
    assert day.activities[0].name == "Belém Tower"


def test_itinerary_activity_optional_fields_default() -> None:
    activity = ItineraryActivity(name="Walk", category="leisure")

    assert activity.time is None
    assert activity.description is None
    assert activity.location is None
    assert activity.latitude is None
    assert activity.longitude is None
    assert activity.duration_minutes is None
    assert activity.estimated_cost is None
    assert activity.currency is None


def test_valid_travel_plan() -> None:
    plan = valid_plan()

    assert plan.request.origin == "Warsaw, Poland"
    assert plan.flight_options[0].airline == "LOT"
    assert plan.hotel_options[0].name == "Hotel Avenida"
    assert plan.weather is not None
    assert plan.places[0].name == "Belém Tower"
    assert plan.itinerary[0].activities[0].name == "Belém Tower"
    assert plan.estimated_total_cost == Decimal("1500.00")
    assert plan.notes == ["Book early"]


def test_travel_plan_collections_default_empty() -> None:
    plan = TravelPlan(request=TravelRequest(**base_kwargs()), currency="EUR")

    assert plan.flight_options == []
    assert plan.hotel_options == []
    assert plan.weather is None
    assert plan.places == []
    assert plan.itinerary == []
    assert plan.estimated_total_cost is None
    assert plan.notes == []


def test_invalid_negative_price() -> None:
    with pytest.raises(ValidationError):
        FlightOption(**flight_kwargs(price=Decimal("-0.01")))


def test_invalid_negative_duration() -> None:
    with pytest.raises(ValidationError):
        FlightOption(**flight_kwargs(duration_minutes=-1))


def test_invalid_negative_stops() -> None:
    with pytest.raises(ValidationError):
        FlightOption(**flight_kwargs(stops=-1))


def test_invalid_negative_hotel_price() -> None:
    with pytest.raises(ValidationError):
        HotelOption(**hotel_kwargs(price_total=Decimal("-5")))


@pytest.mark.parametrize("latitude", [90.1, -90.1, 200.0])
def test_invalid_latitude(latitude: float) -> None:
    with pytest.raises(ValidationError):
        Place(**place_kwargs(latitude=latitude))


@pytest.mark.parametrize("longitude", [180.1, -180.1, 300.0])
def test_invalid_longitude(longitude: float) -> None:
    with pytest.raises(ValidationError):
        Place(**place_kwargs(longitude=longitude))


@pytest.mark.parametrize("rating", [-0.1, 5.1, 10.0])
def test_invalid_rating(rating: float) -> None:
    with pytest.raises(ValidationError):
        HotelOption(**hotel_kwargs(rating=rating))


@pytest.mark.parametrize("currency", ["eur", "EU", "EURO", "12A"])
def test_invalid_currency_in_domain_model(currency: str) -> None:
    with pytest.raises(ValidationError):
        FlightOption(**flight_kwargs(currency=currency))


def test_nested_plan_serialization_round_trip() -> None:
    plan = valid_plan()

    dumped = plan.model_dump()
    assert dumped["request"]["origin"] == "Warsaw, Poland"
    assert dumped["flight_options"][0]["airline"] == "LOT"
    assert dumped["weather"]["days"][0]["weather_code"] == 1

    assert TravelPlan.model_validate(dumped) == plan


def test_decimal_serialization() -> None:
    flight = valid_flight()

    assert flight.model_dump()["price"] == Decimal("199.99")
    assert json.loads(flight.model_dump_json())["price"] == "199.99"


def test_date_and_datetime_serialization() -> None:
    flight = valid_flight()

    assert flight.model_dump()["departure_at"] == datetime(2026, 6, 1, 8, 0)

    as_json = json.loads(flight.model_dump_json())
    assert as_json["departure_at"] == "2026-06-01T08:00:00"
    assert as_json["currency"] == "EUR"


def test_hotel_option_website_url_serialization() -> None:
    hotel = HotelOption(
        name="Central Hotel",
        currency="EUR",
        check_in_date=date(2026, 12, 15),
        check_out_date=date(2026, 12, 17),
        website_url="https://example.com/hotel?a=1&b=2",
    )

    assert hotel.website_url == "https://example.com/hotel?a=1&b=2"
    assert hotel.model_dump()["website_url"] == "https://example.com/hotel?a=1&b=2"
    assert (
        json.loads(hotel.model_dump_json())["website_url"]
        == "https://example.com/hotel?a=1&b=2"
    )


def test_hotel_option_website_url_defaults_to_none() -> None:
    hotel = HotelOption(
        name="Central Hotel",
        currency="EUR",
        check_in_date=date(2026, 12, 15),
        check_out_date=date(2026, 12, 17),
    )

    assert hotel.website_url is None


def test_flight_option_round_trip_fields() -> None:
    from datetime import datetime
    from decimal import Decimal

    from travel_agent.schemas import FlightOption

    option = FlightOption(
        airline="LOT",
        flight_number="LO123",
        departure_airport="WAW",
        arrival_airport="LHR",
        departure_at=datetime(2026, 12, 15, 8, 0),
        arrival_at=datetime(2026, 12, 15, 11, 0),
        duration_minutes=180,
        stops=0,
        price=Decimal("500"),
        currency="PLN",
        return_departure_airport="LHR",
        return_arrival_airport="WAW",
        return_departure_at=datetime(2026, 12, 17, 17, 0),
        return_arrival_at=datetime(2026, 12, 17, 20, 0),
    )

    assert option.has_return is True
    assert option.model_dump()["return_departure_airport"] == "LHR"
    assert option.model_dump()["price"] == Decimal("500")


def test_flight_option_one_way_has_no_return() -> None:
    from datetime import datetime
    from decimal import Decimal

    from travel_agent.schemas import FlightOption

    option = FlightOption(
        airline="LOT",
        departure_airport="WAW",
        arrival_airport="LHR",
        departure_at=datetime(2026, 12, 15, 8, 0),
        arrival_at=datetime(2026, 12, 15, 11, 0),
        duration_minutes=180,
        stops=0,
        price=Decimal("500"),
        currency="PLN",
    )

    assert option.has_return is False
    assert option.return_departure_at is None


def test_flight_option_rejects_invalid_return_duration() -> None:
    from datetime import datetime
    from decimal import Decimal

    import pytest

    from travel_agent.schemas import FlightOption

    with pytest.raises(ValueError):
        FlightOption(
            airline="LOT",
            departure_airport="WAW",
            arrival_airport="LHR",
            departure_at=datetime(2026, 12, 15, 8, 0),
            arrival_at=datetime(2026, 12, 15, 11, 0),
            duration_minutes=180,
            stops=0,
            price=Decimal("500"),
            currency="PLN",
            return_duration_minutes=-1,
        )
