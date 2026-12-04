"""Offline tests for deterministic weather handling (no external calls)."""

import json
from datetime import date
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from travel_agent.graph import nodes
from travel_agent.schemas import DailyWeather, ItineraryDay, TravelPlan, TravelRequest
from travel_agent.weather import (
    STATUS_AVAILABLE,
    STATUS_EMPTY,
    STATUS_FAILED,
    STATUS_NOT_CALLED,
    extract_weather,
    weather_notes,
)


def _request() -> TravelRequest:
    return TravelRequest(
        origin="Warsaw, Poland",
        destination="London, United Kingdom",
        departure_date=date(2026, 12, 15),
        return_date=date(2026, 12, 17),
        adults=1,
    )


def _payload(dates: list[str]) -> dict[str, Any]:
    count = len(dates)
    return {
        "latitude": 51.5074,
        "longitude": -0.1278,
        "timezone": "Europe/London",
        "daily": {
            "time": dates,
            "weather_code": list(range(1, count + 1)),
            "temperature_2m_max": [9.0 + index for index in range(count)],
            "temperature_2m_min": [3.0 + index for index in range(count)],
            "precipitation_probability_max": [20 + index for index in range(count)],
            "precipitation_sum": [0.1 * index for index in range(count)],
            "wind_speed_10m_max": [15.0 + index for index in range(count)],
        },
    }


def _messages(payload: Any) -> list[Any]:
    return [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "get_weather_forecast",
                    "args": {"latitude": 51.5074, "longitude": -0.1278},
                    "id": "w1",
                    "type": "tool_call",
                }
            ],
        ),
        ToolMessage(
            content=[{"type": "text", "text": json.dumps(payload)}],
            tool_call_id="w1",
            name="get_weather_forecast",
        ),
    ]


def test_extract_weather_full_payload() -> None:
    extraction = extract_weather(_messages(_payload(["2026-12-15", "2026-12-16"])))

    assert extraction.status == STATUS_AVAILABLE
    assert extraction.forecast is not None
    assert extraction.forecast.timezone == "Europe/London"
    assert [day.date for day in extraction.forecast.days] == [
        date(2026, 12, 15),
        date(2026, 12, 16),
    ]
    assert extraction.forecast.days[0].temperature_max == 9.0


def test_extract_weather_not_called() -> None:
    extraction = extract_weather([])

    assert extraction.status == STATUS_NOT_CALLED
    assert extraction.forecast is None


def test_extract_weather_tool_error_is_failed() -> None:
    messages = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "get_weather_forecast",
                    "args": {},
                    "id": "w1",
                    "type": "tool_call",
                }
            ],
        ),
        ToolMessage(
            content="provider exploded",
            tool_call_id="w1",
            name="get_weather_forecast",
            status="error",
        ),
    ]

    assert extract_weather(messages).status == STATUS_FAILED


def test_extract_weather_malformed_payload_is_failed() -> None:
    messages = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "get_weather_forecast",
                    "args": {},
                    "id": "w1",
                    "type": "tool_call",
                }
            ],
        ),
        ToolMessage(
            content=[{"type": "text", "text": "not json"}],
            tool_call_id="w1",
            name="get_weather_forecast",
        ),
    ]

    assert extract_weather(messages).status == STATUS_FAILED


def test_extract_weather_empty_daily_is_empty() -> None:
    payload = _payload([])

    extraction = extract_weather(_messages(payload))

    assert extraction.status == STATUS_EMPTY
    assert extraction.forecast is None


def test_weather_notes_full_coverage() -> None:
    extraction = extract_weather(
        _messages(_payload(["2026-12-15", "2026-12-16", "2026-12-17"]))
    )

    assert weather_notes(extraction, _request()) == []


def test_weather_notes_partial_coverage() -> None:
    extraction = extract_weather(_messages(_payload(["2026-12-15"])))

    notes = weather_notes(extraction, _request())

    assert len(notes) == 1
    assert "2026-12-15" in notes[0]
    assert "2026-12-16" in notes[0] and "2026-12-17" in notes[0]


def test_weather_notes_no_coverage() -> None:
    extraction = extract_weather(_messages(_payload(["2026-12-20", "2026-12-21"])))

    notes = weather_notes(extraction, _request())

    assert notes == [
        "Weather forecast is not available yet for the selected travel dates."
    ]


def test_weather_notes_failure_is_distinct() -> None:
    extraction = extract_weather(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "get_weather_forecast",
                        "args": {},
                        "id": "w1",
                        "type": "tool_call",
                    }
                ],
            ),
            ToolMessage(
                content="boom",
                tool_call_id="w1",
                name="get_weather_forecast",
                status="error",
            ),
        ]
    )

    notes = weather_notes(extraction, _request())

    assert any("could not be retrieved" in note for note in notes)


def _plan(weather_days: list[DailyWeather] | None) -> TravelPlan:
    from travel_agent.schemas import WeatherForecast

    weather = (
        WeatherForecast(
            latitude=51.5074,
            longitude=-0.1278,
            timezone="Europe/London",
            forecast_available=True,
            days=weather_days,
        )
        if weather_days is not None
        else None
    )
    return TravelPlan(request=_request(), weather=weather, currency="EUR")


def test_format_plan_includes_weather_for_trip_dates() -> None:
    plan = _plan(
        [
            DailyWeather(
                date=date(2026, 12, 15),
                temperature_min=3.0,
                temperature_max=9.0,
                precipitation_probability=20.0,
                wind_speed_max=15.0,
            ),
            DailyWeather(date=date(2026, 12, 20), temperature_max=5.0),
        ]
    )

    text = nodes._format_plan(plan)

    assert "Weather:" in text
    assert "- 2026-12-15: 3 to 9 °C, 20% precipitation, wind 15 km/h" in text
    assert "- 2026-12-20" not in text


def test_format_plan_omits_weather_when_absent() -> None:
    text = nodes._format_plan(_plan(None))

    assert "Weather:" not in text


def test_plan_serializes_weather() -> None:
    plan = _plan([DailyWeather(date=date(2026, 12, 15), temperature_max=9.0)])

    data = plan.model_dump(mode="json")

    assert data["weather"]["days"][0]["date"] == "2026-12-15"
    assert data["weather"]["timezone"] == "Europe/London"


def test_format_plan_with_itinerary_still_works() -> None:
    plan = _plan([DailyWeather(date=date(2026, 12, 15), temperature_max=9.0)])
    plan.itinerary.append(ItineraryDay(date=date(2026, 12, 15), title="Arrival"))

    text = nodes._format_plan(plan)

    assert "Weather:" in text
    assert "Itinerary:" in text


def test_weather_code_descriptions() -> None:
    from travel_agent.weather import weather_code_description

    expected = {
        0: "Clear sky",
        1: "Mainly clear",
        2: "Partly cloudy",
        3: "Overcast",
        45: "Fog",
        51: "Light drizzle",
        56: "Light freezing drizzle",
        61: "Slight rain",
        66: "Light freezing rain",
        71: "Slight snowfall",
        77: "Snow grains",
        80: "Slight rain showers",
        85: "Slight snow showers",
        95: "Thunderstorm",
        96: "Thunderstorm with slight hail",
    }
    for code, description in expected.items():
        assert weather_code_description(code) == description


def test_weather_code_unknown_and_missing() -> None:
    from travel_agent.weather import weather_code_description

    assert weather_code_description(None) is None
    assert weather_code_description(999) is None


def test_format_plan_includes_condition_and_numbers() -> None:
    plan = _plan(
        [
            DailyWeather(
                date=date(2026, 12, 15),
                weather_code=2,
                temperature_min=3.0,
                temperature_max=9.0,
                precipitation_probability=20.0,
                wind_speed_max=15.0,
            )
        ]
    )

    text = nodes._format_plan(plan)

    assert "Partly cloudy" in text
    assert "3 to 9 °C" in text
    assert "20% precipitation" in text
    assert "wind 15 km/h" in text


def test_format_plan_omits_unknown_condition() -> None:
    plan = _plan(
        [DailyWeather(date=date(2026, 12, 15), weather_code=999, temperature_max=9.0)]
    )

    text = nodes._format_plan(plan)

    assert "- 2026-12-15: up to 9 °C" in text
    assert "999" not in text


def test_format_plan_only_shows_trip_dates() -> None:
    plan = _plan(
        [
            DailyWeather(date=date(2026, 12, 14), weather_code=0, temperature_max=5.0),
            DailyWeather(date=date(2026, 12, 15), weather_code=0, temperature_max=9.0),
            DailyWeather(date=date(2026, 12, 18), weather_code=0, temperature_max=6.0),
        ]
    )

    text = nodes._format_plan(plan)

    assert "- 2026-12-15: Clear sky, up to 9 °C" in text
    assert "2026-12-14" not in text
    assert "2026-12-18" not in text


def test_format_plan_omits_weather_when_no_trip_dates_covered() -> None:
    plan = _plan(
        [DailyWeather(date=date(2026, 12, 20), weather_code=0, temperature_max=5.0)]
    )

    text = nodes._format_plan(plan)

    assert "Weather:" not in text
    assert "2026-12-20" not in text


def test_format_plan_partial_coverage_shows_only_covered_trip_dates() -> None:
    plan = _plan(
        [DailyWeather(date=date(2026, 12, 15), weather_code=61, temperature_max=9.0)]
    )

    text = nodes._format_plan(plan)

    assert "Weather:" in text
    assert "- 2026-12-15: Slight rain, up to 9 °C" in text
    assert "- 2026-12-16" not in text
    assert "- 2026-12-17" not in text


# --- Trip-date handling (request dates, no today fallback, partial coverage) ---


def test_extract_weather_restricts_days_to_trip_period() -> None:
    extraction = extract_weather(
        _messages(
            _payload(
                ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]
            )
        ),
        _request(),
    )

    assert extraction.status == STATUS_AVAILABLE
    assert extraction.forecast is not None
    assert [day.date for day in extraction.forecast.days] == [
        date(2026, 12, 15),
        date(2026, 12, 16),
        date(2026, 12, 17),
    ]
    # Timezone from the destination is preserved.
    assert extraction.forecast.timezone == "Europe/London"


def test_extract_weather_boundary_dates_are_inclusive() -> None:
    extraction = extract_weather(
        _messages(_payload(["2026-12-15", "2026-12-17"])), _request()
    )

    assert extraction.forecast is not None
    assert [day.date for day in extraction.forecast.days] == [
        date(2026, 12, 15),
        date(2026, 12, 17),
    ]


def test_extract_weather_without_request_keeps_provider_days() -> None:
    # Backward compatible: with no request the raw provider days are preserved.
    extraction = extract_weather(_messages(_payload(["2026-12-14", "2026-12-15"])))

    assert extraction.forecast is not None
    assert [day.date for day in extraction.forecast.days] == [
        date(2026, 12, 14),
        date(2026, 12, 15),
    ]


def test_extract_weather_no_trip_dates_is_empty_not_today_fallback() -> None:
    # The provider only returned dates outside the trip period; nothing is
    # substituted and no unrelated forecast is surfaced.
    extraction = extract_weather(
        _messages(_payload(["2026-12-04", "2026-12-05"])), _request()
    )

    assert extraction.status == STATUS_EMPTY
    assert extraction.forecast is None


def test_weather_notes_unavailable_when_provider_covers_no_trip_dates() -> None:
    extraction = extract_weather(_messages(_payload(["2026-12-04"])), _request())

    assert weather_notes(extraction, _request()) == [
        "Weather forecast is not available yet for the selected travel dates."
    ]


def test_weather_notes_partial_when_provider_covers_a_subset() -> None:
    extraction = extract_weather(
        _messages(_payload(["2026-12-04", "2026-12-15", "2026-12-16"])), _request()
    )

    assert extraction.forecast is not None
    assert [day.date for day in extraction.forecast.days] == [
        date(2026, 12, 15),
        date(2026, 12, 16),
    ]
    notes = weather_notes(extraction, _request())
    assert len(notes) == 1
    assert "2026-12-17" in notes[0]
    assert "2026-12-04" not in notes[0]


def test_destination_prompt_requests_exact_trip_dates() -> None:
    prompt = nodes._destination_prompt(_request())

    assert "get_weather_forecast" in prompt
    assert "start_date=2026-12-15" in prompt
    assert "end_date=2026-12-17" in prompt
