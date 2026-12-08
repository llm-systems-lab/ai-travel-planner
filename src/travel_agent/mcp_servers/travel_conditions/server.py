"""Travel Conditions MCP server exposing Infoplaza weather forecast tools.

The server reuses the existing :class:`InfoplazaClient` and shares a single
client for the whole server lifetime via a lifespan context manager. The API key
comes from the server process environment (passed by the launching agent) and is
never logged.

Run with stdio transport::

    uv run python -m travel_agent.mcp_servers.travel_conditions.server
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import date
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from travel_agent.config import get_settings
from travel_agent.integrations.infoplaza import (
    DAILY_FIELDS,
    InfoplazaClient,
    InfoplazaError,
    epoch_to_local_date,
)
from travel_agent.schemas import (
    MAX_LATITUDE,
    MAX_LONGITUDE,
    MIN_LATITUDE,
    MIN_LONGITUDE,
)


@asynccontextmanager
async def _lifespan(_server: MCPServer) -> AsyncGenerator[InfoplazaClient]:
    """Provide a single shared ``InfoplazaClient`` for the server's lifetime."""
    api_key = get_settings().infoplaza_api_key
    async with InfoplazaClient(api_key=api_key) as client:
        yield client


server = MCPServer("travel-conditions", lifespan=_lifespan)


def _client(ctx: Context[InfoplazaClient]) -> InfoplazaClient:
    return ctx.request_context.lifespan_context


_FORECAST_FIELDS = ("latitude", "longitude", "timezone")

# Infoplaza accepts a daily forecast horizon of 1 to 15 days.
MIN_FORECAST_DAYS = 1
MAX_FORECAST_DAYS = 15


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
    if isinstance(daily, list):
        pruned["daily"] = [
            {key: entry[key] for key in DAILY_FIELDS if key in entry}
            for entry in daily
            if isinstance(entry, dict)
        ]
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


def _days_until(end: date) -> int:
    """Return the horizon (days from today) needed to reach ``end``, clamped.

    Infoplaza always forecasts from the current moment and caps the daily
    horizon at 15 days, so only the span from today to ``end`` is requested.
    """
    span = (end - date.today()).days + 1
    return max(MIN_FORECAST_DAYS, min(span, MAX_FORECAST_DAYS))


def _filter_daily_window(payload: Any, start: date, end: date) -> Any:
    """Keep only the daily entries whose local date falls within ``[start, end]``."""
    if not isinstance(payload, dict):
        return payload
    daily = payload.get("daily")
    if not isinstance(daily, list):
        return payload
    timezone = payload.get("timezone")
    if not isinstance(timezone, str) or not timezone:
        return payload

    kept: list[Any] = []
    for entry in daily:
        if not isinstance(entry, dict):
            continue
        day = epoch_to_local_date(entry.get("time"), timezone)
        if day is not None and start <= day <= end:
            kept.append(entry)
    return {**payload, "daily": kept}


@server.tool()
async def get_weather_forecast(
    ctx: Context[InfoplazaClient],
    latitude: float,
    longitude: float,
    start_date: str | None = None,
    end_date: str | None = None,
    forecast_days: int = 7,
) -> dict[str, Any]:
    """Retrieve a daily weather forecast for the given coordinates.

    When ``start_date`` and ``end_date`` (ISO ``YYYY-MM-DD``) are provided the
    forecast horizon is sized to reach ``end_date`` and the returned days are
    filtered to that trip period, so the result never substitutes today's
    weather. ``forecast_days`` (1-15) is only used when no date window is given.
    Infoplaza has no explicit date parameters, so dates beyond its 15-day
    horizon yield no days rather than a fallback.
    """
    client = _client(ctx)
    _validate_coordinates(latitude, longitude)
    _require_range("forecast_days", forecast_days, MIN_FORECAST_DAYS, MAX_FORECAST_DAYS)
    window = _parse_window(start_date, end_date)
    try:
        if window is None:
            response = await client.get_forecast(
                latitude, longitude, max_daily=forecast_days
            )
        else:
            start, end = window
            response = await client.get_forecast(
                latitude, longitude, max_daily=_days_until(end)
            )
    except InfoplazaError as exc:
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
