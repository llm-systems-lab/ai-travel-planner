"""Travel Conditions MCP server exposing Open-Meteo weather forecast tools.

The server reuses the existing :class:`OpenMeteoClient` and shares a single
client for the whole server lifetime via a lifespan context manager.

Run with stdio transport::

    uv run python -m travel_agent.mcp_servers.travel_conditions.server
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import date
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from travel_agent.integrations.open_meteo import OpenMeteoClient, OpenMeteoError
from travel_agent.schemas import (
    MAX_LATITUDE,
    MAX_LONGITUDE,
    MIN_LATITUDE,
    MIN_LONGITUDE,
)


@asynccontextmanager
async def _lifespan(_server: MCPServer) -> AsyncGenerator[OpenMeteoClient]:
    """Provide a single shared ``OpenMeteoClient`` for the server's lifetime."""
    async with OpenMeteoClient() as client:
        yield client


server = MCPServer("travel-conditions", lifespan=_lifespan)


def _client(ctx: Context[OpenMeteoClient]) -> OpenMeteoClient:
    return ctx.request_context.lifespan_context


_FORECAST_FIELDS = ("latitude", "longitude", "timezone")
_DAILY_FIELDS = (
    "time",
    "weather_code",
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_probability_max",
    "precipitation_sum",
    "wind_speed_10m_max",
)

# Open-Meteo accepts a forecast horizon of 1 to 16 days.
MIN_FORECAST_DAYS = 1
MAX_FORECAST_DAYS = 16


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _require_range(name: str, value: Any, low: int | float, high: int | float) -> None:
    """Reject an out-of-range MCP tool argument before any HTTP call."""
    if not _is_number(value) or not (float(low) <= float(value) <= float(high)):
        raise ValueError(f"{name} must be between {low} and {high}")


def _validate_coordinates(latitude: Any, longitude: Any) -> None:
    _require_range("latitude", latitude, MIN_LATITUDE, MAX_LATITUDE)
    _require_range("longitude", longitude, MIN_LONGITUDE, MAX_LONGITUDE)


def _prune_forecast(response: Any) -> Any:
    """Keep only the forecast fields consumed by ``weather.py``."""
    if not isinstance(response, dict):
        return response
    pruned: dict[str, Any] = {
        key: response[key] for key in _FORECAST_FIELDS if key in response
    }
    daily = response.get("daily")
    if isinstance(daily, dict):
        pruned["daily"] = {key: daily[key] for key in _DAILY_FIELDS if key in daily}
    return pruned


def _parse_window(start_date: Any, end_date: Any) -> tuple[date, date] | None:
    """Parse an inclusive ISO date window, or ``None`` when it is unusable."""
    if start_date is None or end_date is None:
        return None
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except (TypeError, ValueError):
        return None
    if start > end:
        return None
    return start, end


def _is_out_of_range(exc: OpenMeteoError) -> bool:
    """True when the provider rejected the dates as outside its forecast range."""
    message = str(exc).lower()
    return "out of allowed range" in message or "out of range" in message


def _filter_daily_window(payload: Any, start: date, end: date) -> Any:
    """Keep only the daily entries whose date falls within ``[start, end]``."""
    if not isinstance(payload, dict):
        return payload
    daily = payload.get("daily")
    if not isinstance(daily, dict):
        return payload
    times = daily.get("time")
    if not isinstance(times, list):
        return payload

    keep: list[bool] = []
    for raw in times:
        try:
            day = date.fromisoformat(raw)
        except (TypeError, ValueError):
            keep.append(False)
            continue
        keep.append(start <= day <= end)

    filtered: dict[str, Any] = {}
    for key, series in daily.items():
        if isinstance(series, list) and len(series) == len(keep):
            filtered[key] = [
                value
                for value, in_window in zip(series, keep, strict=True)
                if in_window
            ]
        else:
            filtered[key] = series
    return {**payload, "daily": filtered}


@server.tool()
async def get_weather_forecast(
    ctx: Context[OpenMeteoClient],
    latitude: float,
    longitude: float,
    start_date: str | None = None,
    end_date: str | None = None,
    forecast_days: int = 7,
) -> dict[str, Any]:
    """Retrieve a daily weather forecast for the given coordinates.

    When ``start_date`` and ``end_date`` (ISO ``YYYY-MM-DD``) are provided the
    forecast is requested for exactly that trip period and the returned days are
    filtered to it, so the result never starts from today by accident.

    ``forecast_days`` (Open-Meteo supports 1-16) is only used when no date window
    is given. Open-Meteo's forecast has a finite horizon: dates outside it yield
    no days (``{"daily": {"time": []}}``) rather than a fallback to today.
    """
    client = _client(ctx)
    _validate_coordinates(latitude, longitude)
    _require_range("forecast_days", forecast_days, MIN_FORECAST_DAYS, MAX_FORECAST_DAYS)
    window = _parse_window(start_date, end_date)
    try:
        if window is None:
            response = await client.get_forecast(latitude, longitude, forecast_days)
        else:
            start, end = window
            response = await client.get_forecast(
                latitude, longitude, start_date=start, end_date=end
            )
    except OpenMeteoError as exc:
        if window is not None and _is_out_of_range(exc):
            # The requested dates are outside Open-Meteo's forecast horizon:
            # report no days for them instead of substituting today's forecast.
            return {"daily": {"time": []}}
        raise RuntimeError(f"Weather forecast request failed: {exc}") from exc
    pruned = _prune_forecast(response)
    if window is not None:
        start, end = window
        pruned = _filter_daily_window(pruned, start, end)
    return pruned


def main() -> None:
    """Run the server using stdio transport."""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
