"""Asynchronous client for the Infoplaza Weather Forecast API.

The API key is sent only in the ``X-API-Key`` request header and is never logged.

See the official documentation:
- https://platform.infoplaza.com/reference/v1-weather-forecast
"""

from __future__ import annotations

from typing import Any

import httpx

from travel_agent.http_logging import request_with_logging, sanitize_text

INFOPLAZA_BASE_URL = "https://api.infoplaza.com/v1/weather/forecast"
DEFAULT_TIMEOUT_SECONDS = 30.0

# Infoplaza credits: a short period (<= 5 days) costs 1 credit while a longer
# period (up to 15 days) costs 3 credits. The default is 5 days.
DEFAULT_MAX_DAILY = 5
MAX_DAILY = 15


class InfoplazaError(RuntimeError):
    """Raised when an Infoplaza request cannot be completed."""


def _error_detail(payload: dict[str, Any]) -> str:
    """Return a short, log-safe message from an unsuccessful envelope."""
    error = payload.get("error")
    if isinstance(error, dict):
        detail = error.get("message") or error.get("code")
        if detail:
            return str(detail)
    elif error:
        return str(error)
    message = payload.get("message")
    if message:
        return str(message)
    return "the request was not successful"


def _unwrap_response(payload: dict[str, Any]) -> dict[str, Any]:
    """Return the forecast object from the Infoplaza response envelope.

    Infoplaza wraps every response as ``{"success": bool, "data": {...}, ...}``;
    the forecast lives under ``data``. An unsuccessful envelope raises
    :class:`InfoplazaError` instead of yielding an empty forecast, and a response
    that is not wrapped is returned unchanged.
    """
    if payload.get("success") is False:
        raise InfoplazaError(f"Infoplaza error: {_error_detail(payload)}")
    data = payload.get("data")
    if isinstance(data, dict):
        return data
    return payload


class InfoplazaClient:
    """Async Infoplaza client for daily weather forecasts.

    The client can be used as an async context manager so the underlying
    ``httpx.AsyncClient`` is closed deterministically::

        async with InfoplazaClient(api_key=key) as client:
            forecast = await client.get_forecast(52.52, 13.41)
    """

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = INFOPLAZA_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None

    async def __aenter__(self) -> InfoplazaClient:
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
        if not self._api_key:
            raise InfoplazaError("INFOPLAZA_API_KEY is not configured.")
        client = self._get_client()
        try:
            response = await request_with_logging(
                client,
                "GET",
                self._base_url,
                params=params,
                headers={"X-API-Key": self._api_key},
            )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise InfoplazaError("Infoplaza request timed out.") from exc
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code
            if status_code == 429:
                raise InfoplazaError(
                    "Infoplaza rate limit exceeded (HTTP 429)."
                ) from exc
            raise InfoplazaError(f"Infoplaza returned HTTP {status_code}.") from exc
        except httpx.HTTPError as exc:
            raise InfoplazaError(
                f"Infoplaza request failed: {sanitize_text(str(exc))}"
            ) from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise InfoplazaError(
                "Infoplaza returned an invalid JSON response."
            ) from exc

        if not isinstance(data, dict):
            raise InfoplazaError("Infoplaza returned an unexpected response type.")

        return _unwrap_response(data)

    async def get_forecast(
        self,
        latitude: float,
        longitude: float,
        max_daily: int = DEFAULT_MAX_DAILY,
        *,
        max_hourly: int | None = None,
        max_minutely: int | None = None,
        max_daypartly: int | None = None,
    ) -> dict[str, Any]:
        """Retrieve a daily weather forecast for the given coordinates.

        Only ``lat``, ``lon`` and ``max_daily`` are requested by default so the
        response stays small and the credit cost low; the optional horizon
        parameters are sent only when explicitly provided. The forecast always
        starts from now, so ``max_daily`` must span far enough to reach the trip
        dates (Infoplaza has no ``start_date``/``end_date`` parameters).
        """
        params: dict[str, Any] = {
            "lat": latitude,
            "lon": longitude,
            "max_daily": max_daily,
        }
        if max_hourly is not None:
            params["max_hourly"] = max_hourly
        if max_minutely is not None:
            params["max_minutely"] = max_minutely
        if max_daypartly is not None:
            params["max_daypartly"] = max_daypartly
        return await self._get(params)
