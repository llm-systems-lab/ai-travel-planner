"""Deterministic Infoplaza weather extraction and coverage notes.

Weather is optional enrichment: a missing or unavailable forecast never blocks
planning. This module parses the raw Infoplaza tool payloads (rather than
trusting model-authored weather), reports how the forecast request went, and
derives user-facing notes from the dates the provider actually returned.
"""

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from travel_agent.integrations.infoplaza import epoch_to_local_date, icon_code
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

# Infoplaza daily fields mapped to ``DailyWeather`` fields. Probability is
# scaled from 0-1 to 0-100 and wind speed from m/s to km/h while parsing.
_DAILY_FIELDS = (
    ("temperatureHigh", "temperature_max"),
    ("temperatureLow", "temperature_min"),
    ("precipIntensity", "precipitation_intensity"),
)

_WIND_MS_TO_KMH = 3.6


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
    """Build daily records from an Infoplaza ``daily`` list payload."""
    daily = payload.get("daily")
    if not isinstance(daily, list):
        return []
    timezone = payload.get("timezone")
    if not isinstance(timezone, str) or not timezone:
        return []

    days: list[DailyWeather] = []
    for entry in daily:
        if not isinstance(entry, dict):
            continue
        day = epoch_to_local_date(entry.get("time"), timezone)
        if day is None:
            continue

        values: dict[str, Any] = {
            model_field: _number(entry.get(source_key))
            for source_key, model_field in _DAILY_FIELDS
        }
        probability = _number(entry.get("precipProbability"))
        if probability is not None:
            probability = min(max(probability * 100.0, 0.0), 100.0)
        wind = _number(entry.get("windSpeed"))
        wind_kmh = wind * _WIND_MS_TO_KMH if wind is not None else None
        days.append(
            DailyWeather(
                date=day,
                icon_code=icon_code(entry),
                precipitation_probability=probability,
                wind_speed_max=wind_kmh,
                **values,
            )
        )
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
