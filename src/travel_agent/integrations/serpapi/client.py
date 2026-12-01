"""Asynchronous client for the SerpApi Google Flights and Google Hotels APIs.

See the official documentation:
- https://serpapi.com/google-flights-api
- https://serpapi.com/google-hotels-api
"""

import logging
from typing import Any

import httpx

from travel_agent.config import Settings, get_settings
from travel_agent.http_logging import request_with_logging, sanitize_text

SERPAPI_BASE_URL = "https://serpapi.com/search"
DEFAULT_TIMEOUT_SECONDS = 30.0

logger = logging.getLogger(__name__)


class SerpApiError(RuntimeError):
    """Raised when a SerpApi request cannot be completed."""


class SerpApiClient:
    """Async SerpApi client for flight and hotel searches.

    The client can be used as an async context manager so the underlying
    ``httpx.AsyncClient`` is closed deterministically::

        async with SerpApiClient() as client:
            data = await client.search_flights(...)
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = SERPAPI_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        client: httpx.AsyncClient | None = None,
        settings: Settings | None = None,
    ) -> None:
        resolved_settings = settings or get_settings()
        resolved_key = api_key or resolved_settings.serpapi_api_key
        if not resolved_key:
            raise SerpApiError(
                "SERPAPI_API_KEY is not configured. "
                "Set it in the environment or `.env`."
            )

        self._api_key = resolved_key
        self._base_url = base_url
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None

    async def __aenter__(self) -> "SerpApiClient":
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

    async def _search(self, engine: str, params: dict[str, Any]) -> dict[str, Any]:
        query: dict[str, Any] = {"engine": engine, "api_key": self._api_key}
        query.update(params)

        client = self._get_client()
        try:
            response = await request_with_logging(
                client, "GET", self._base_url, params=query
            )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise SerpApiError("SerpApi request timed out.") from exc
        except httpx.HTTPStatusError as exc:
            raise SerpApiError(
                f"SerpApi returned HTTP {exc.response.status_code}."
            ) from exc
        except httpx.HTTPError as exc:
            raise SerpApiError(
                f"SerpApi request failed: {sanitize_text(str(exc))}"
            ) from exc
        try:
            data = response.json()
        except ValueError as exc:
            raise SerpApiError("SerpApi returned an invalid JSON response.") from exc

        if not isinstance(data, dict):
            raise SerpApiError("SerpApi returned an unexpected response type.")

        error = data.get("error")
        if error:
            raise SerpApiError(f"SerpApi error: {error}")

        return data

    async def search_flights(
        self,
        *,
        departure_id: str,
        arrival_id: str,
        outbound_date: str,
        return_date: str | None = None,
        departure_token: str | None = None,
        **params: Any,
    ) -> dict[str, Any]:
        """Search Google Flights via SerpApi.

        Required parameters follow the Google Flights API documentation:
        ``departure_id``, ``arrival_id`` and ``outbound_date``. The ``type``
        parameter is derived from ``return_date`` (``"1"`` for a round trip,
        ``"2"`` for one way). Additional supported parameters (for example
        ``adults`` or ``currency``) can be passed as keyword arguments.

        For round trips, SerpApi returns the outbound options first; pass the
        outbound option's ``departure_token`` to retrieve its return flights.
        """
        query: dict[str, Any] = {
            "departure_id": departure_id,
            "arrival_id": arrival_id,
            "outbound_date": outbound_date,
        }
        if return_date is not None:
            query["return_date"] = return_date
        if departure_token is not None:
            query["departure_token"] = departure_token
        query.update(params)
        # Google Flights: "1" is round trip (has a return date), "2" is one way.
        query["type"] = "1" if return_date is not None else "2"
        # Temporary diagnostic logging: sanitized Google Flights parameters only
        # (never the API key).
        logger.info(
            "Google Flights request: departure_id=%s arrival_id=%s "
            "outbound_date=%s return_date=%s type=%s has_departure_token=%s",
            query["departure_id"],
            query["arrival_id"],
            query["outbound_date"],
            query.get("return_date"),
            query["type"],
            departure_token is not None,
        )
        return await self._search("google_flights", query)

    async def search_hotels(
        self,
        *,
        q: str,
        check_in_date: str,
        check_out_date: str,
        **params: Any,
    ) -> dict[str, Any]:
        """Search Google Hotels via SerpApi.

        Required parameters follow the Google Hotels API documentation: ``q``,
        ``check_in_date`` and ``check_out_date``. Additional supported
        parameters (for example ``adults`` or ``currency``) can be passed as
        keyword arguments.
        """
        query: dict[str, Any] = {
            "q": q,
            "check_in_date": check_in_date,
            "check_out_date": check_out_date,
        }
        query.update(params)
        return await self._search("google_hotels", query)
