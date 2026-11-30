"""Asynchronous client for the Open-Meteo forecast API.

Open-Meteo does not require an API key.

See the official documentation:
- https://open-meteo.com/en/docs
"""

from typing import Any

import httpx

from travel_agent.http_logging import request_with_logging, sanitize_text

OPEN_METEO_BASE_URL = "https://api.open-meteo.com/v1/forecast"
DEFAULT_TIMEOUT_SECONDS = 30.0

DAILY_VARIABLES = [
    "weather_code",
    "temperature_2m_max",
    "temperature_2m_min",
    "precipitation_probability_max",
    "precipitation_sum",
    "wind_speed_10m_max",
]


class OpenMeteoError(RuntimeError):
    """Raised when an Open-Meteo request cannot be completed."""


class OpenMeteoClient:
    """Async Open-Meteo client for daily weather forecasts.

    The client can be used as an async context manager so the underlying
    ``httpx.AsyncClient`` is closed deterministically::

        async with OpenMeteoClient() as client:
            forecast = await client.get_forecast(52.52, 13.41)
    """

    def __init__(
        self,
        *,
        base_url: str = OPEN_METEO_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None

    async def __aenter__(self) -> "OpenMeteoClient":
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying HTTP client if this instance owns it."""
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def _get(self, params: dict[str, Any]) -> dict[str, Any]:
        client = self._get_client()
        try:
            response = await request_with_logging(
                client, "GET", self._base_url, params=params
            )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise OpenMeteoError("Open-Meteo request timed out.") from exc
        except httpx.HTTPStatusError as exc:
            raise OpenMeteoError(
                f"Open-Meteo returned HTTP {exc.response.status_code}."
            ) from exc
        except httpx.HTTPError as exc:
            raise OpenMeteoError(
                f"Open-Meteo request failed: {sanitize_text(str(exc))}"
            ) from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise OpenMeteoError(
                "Open-Meteo returned an invalid JSON response."
            ) from exc

        if not isinstance(data, dict):
            raise OpenMeteoError("Open-Meteo returned an unexpected response type.")

        if data.get("error"):
            reason = data.get("reason", "unknown error")
            raise OpenMeteoError(f"Open-Meteo error: {reason}")

        return data

    async def get_forecast(
        self,
        latitude: float,
        longitude: float,
        forecast_days: int = 7,
        **params: Any,
    ) -> dict[str, Any]:
        """Retrieve a daily weather forecast for the given coordinates.

        Requests the daily ``weather_code``, ``temperature_2m_max``,
        ``temperature_2m_min``, ``precipitation_probability_max``,
        ``precipitation_sum`` and ``wind_speed_10m_max`` variables with the
        timezone set to ``auto``. Additional API parameters (for example
        ``temperature_unit`` or ``wind_speed_unit``) can be passed as keyword
        arguments.
        """
        query: dict[str, Any] = {
            "latitude": latitude,
            "longitude": longitude,
            "daily": ",".join(DAILY_VARIABLES),
            "forecast_days": forecast_days,
            "timezone": "auto",
        }
        query.update(params)
        return await self._get(query)
