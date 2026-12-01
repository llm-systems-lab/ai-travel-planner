"""Travel Conditions MCP server exposing Open-Meteo weather forecast tools.

The server reuses the existing :class:`OpenMeteoClient` and shares a single
client for the whole server lifetime via a lifespan context manager.

Run with stdio transport::

    uv run python -m travel_agent.mcp_servers.travel_conditions.server
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from travel_agent.integrations.open_meteo import OpenMeteoClient, OpenMeteoError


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


@server.tool()
async def get_weather_forecast(
    ctx: Context[OpenMeteoClient],
    latitude: float,
    longitude: float,
    forecast_days: int = 7,
) -> dict[str, Any]:
    """Retrieve a daily weather forecast for the given coordinates.

    ``forecast_days`` is the number of forecast days (Open-Meteo supports
    1-16). Returns the daily weather information consumed downstream (weather
    code, temperatures, precipitation and wind), the coordinates and timezone.
    """
    client = _client(ctx)
    try:
        response = await client.get_forecast(latitude, longitude, forecast_days)
    except OpenMeteoError as exc:
        raise RuntimeError(f"Weather forecast request failed: {exc}") from exc
    return _prune_forecast(response)


def main() -> None:
    """Run the server using stdio transport."""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
