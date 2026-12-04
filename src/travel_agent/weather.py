"""Deterministic Open-Meteo weather extraction and coverage notes.

Weather is optional enrichment: a missing or unavailable forecast never blocks
planning. This module parses the raw Open-Meteo tool payloads (rather than
trusting model-authored weather), reports how the forecast request went, and
derives user-facing notes from the dates the provider actually returned.
"""

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from travel_agent.places import tool_message_payload
from travel_agent.schemas import DailyWeather, TravelRequest, WeatherForecast

logger = logging.getLogger(__name__)

WEATHER_TOOL_NAMES = (
    "get_weather_forecast",
    "travel-conditions_get_weather_forecast",
)

STATUS_NOT_CALLED = "not_called"  # the weather tool was never invoked
STATUS_FAILED = "failed"  # the tool errored or returned an unusable payload
STATUS_EMPTY = "empty"  # a payload arrived but contained no usable daily data
STATUS_AVAILABLE = "available"  # at least one forecast day was parsed

_DAILY_FIELDS = (
    ("weather_code", "weather_code"),
    ("temperature_2m_max", "temperature_max"),
    ("temperature_2m_min", "temperature_min"),
    ("precipitation_probability_max", "precipitation_probability"),
    ("precipitation_sum", "precipitation_sum"),
    ("wind_speed_10m_max", "wind_speed_max"),
)

# Open-Meteo WMO weather interpretation codes mapped to short English
# descriptions. Unknown or missing codes are reported as ``None``.
WEATHER_CODE_DESCRIPTIONS: dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snowfall",
    73: "Moderate snowfall",
    75: "Heavy snowfall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def weather_code_description(code: int | None) -> str | None:
    """Return the English description for a WMO weather code, or ``None``."""
    if code is None:
        return None
    return WEATHER_CODE_DESCRIPTIONS.get(code)


@dataclass(frozen=True)
class WeatherExtraction:
    """Result of scanning the agent's tool messages for a weather forecast."""

    forecast: WeatherForecast | None
    status: str


def _tool_call_index(messages: list[Any]) -> dict[str, str]:
    """Map ``tool_call_id`` to the tool name from assistant messages."""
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


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _daily_days(payload: dict[str, Any]) -> list[DailyWeather]:
    """Build daily records from an Open-Meteo ``daily`` payload."""
    daily = payload.get("daily")
    if not isinstance(daily, dict):
        return []
    times = daily.get("time")
    if not isinstance(times, list):
        return []

    days: list[DailyWeather] = []
    for index, raw_date in enumerate(times):
        if not isinstance(raw_date, str):
            continue
        try:
            day = date.fromisoformat(raw_date)
        except ValueError:
            continue

        values: dict[str, Any] = {}
        for source_key, model_field in _DAILY_FIELDS:
            series = daily.get(source_key)
            if isinstance(series, list) and index < len(series):
                raw_value = series[index]
            else:
                raw_value = None
            if model_field == "weather_code":
                values[model_field] = raw_value if isinstance(raw_value, int) else None
            else:
                values[model_field] = _number(raw_value)
        days.append(DailyWeather(date=day, **values))
    return days


def extract_weather(
    messages: list[Any], request: TravelRequest | None = None
) -> WeatherExtraction:
    """Parse a forecast from the agent's weather tool messages.

    Returns a :class:`WeatherExtraction` whose status distinguishes a missing
    call (``not_called``), a tool/integration failure (``failed``), a payload
    with no usable daily data (``empty``), and a usable forecast
    (``available``). The latest usable payload wins.

    When ``request`` is given, the parsed days are restricted to the requested
    trip period (``departure_date``..``return_date`` inclusive), so entries for
    other dates are never surfaced as the trip's forecast.
    """
    index = _tool_call_index(messages)
    saw_message = False
    saw_error = False
    saw_payload = False
    forecast: WeatherForecast | None = None

    for message in messages:
        tool_name = getattr(message, "name", None)
        tool_call_id = getattr(message, "tool_call_id", None)
        if isinstance(tool_call_id, str) and tool_call_id in index:
            tool_name = index[tool_call_id]
        if tool_name not in WEATHER_TOOL_NAMES:
            continue

        saw_message = True
        if getattr(message, "status", None) == "error":
            saw_error = True
            continue

        payload = tool_message_payload(message)
        if not isinstance(payload, dict):
            continue
        saw_payload = True

        days = _daily_days(payload)
        if request is not None:
            days = [
                day
                for day in days
                if request.departure_date <= day.date <= request.return_date
            ]
        latitude = _number(payload.get("latitude"))
        longitude = _number(payload.get("longitude"))
        timezone = payload.get("timezone")
        if not days or latitude is None or longitude is None:
            continue
        if not isinstance(timezone, str) or not timezone:
            continue
        forecast = WeatherForecast(
            latitude=latitude,
            longitude=longitude,
            timezone=timezone,
            forecast_available=True,
            days=days,
        )

    if forecast is not None:
        status = STATUS_AVAILABLE
    elif saw_error:
        status = STATUS_FAILED
    elif saw_payload:
        status = STATUS_EMPTY
    elif saw_message or any(name in WEATHER_TOOL_NAMES for name in index.values()):
        # A call was made but no usable message came back.
        status = STATUS_FAILED
    else:
        status = STATUS_NOT_CALLED

    if status == STATUS_FAILED:
        logger.warning("Weather forecast request failed or returned no usable data.")

    return WeatherExtraction(forecast=forecast, status=status)


def _trip_dates(request: TravelRequest) -> list[date]:
    days: list[date] = []
    current = request.departure_date
    while current <= request.return_date:
        days.append(current)
        current = current + timedelta(days=1)
    return days


def weather_notes(extraction: WeatherExtraction, request: TravelRequest) -> list[str]:
    """Return concise user-facing notes about weather availability and coverage.

    A provider/integration failure is reported distinctly from a forecast that
    simply does not cover the trip dates yet. Partial coverage lists both the
    covered and missing dates.
    """
    if extraction.status == STATUS_FAILED:
        return [
            "Weather forecast could not be retrieved from the provider; the plan "
            "continues without it."
        ]

    forecast = extraction.forecast
    if forecast is None:
        return ["Weather forecast is not available yet for the selected travel dates."]

    forecast_dates = {day.date for day in forecast.days}
    trip_dates = _trip_dates(request)
    covered = [day for day in trip_dates if day in forecast_dates]
    missing = [day for day in trip_dates if day not in forecast_dates]

    if not covered:
        return ["Weather forecast is not available yet for the selected travel dates."]
    if missing:
        covered_text = ", ".join(str(day) for day in covered)
        missing_text = ", ".join(str(day) for day in missing)
        return [
            f"Weather forecast is available for {covered_text}; the remaining "
            f"dates ({missing_text}) are not covered yet."
        ]
    return []
