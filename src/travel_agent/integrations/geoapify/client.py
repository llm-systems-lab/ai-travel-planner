"""Asynchronous client for the Geoapify Geocoding and Places APIs.

See the official documentation:
- https://apidocs.geoapify.com/docs/geocoding/
- https://apidocs.geoapify.com/docs/places/
"""

from typing import Any

import httpx

from travel_agent.config import Settings, get_settings
from travel_agent.http_logging import request_with_logging, sanitize_text

GEOAPIFY_BASE_URL = "https://api.geoapify.com"
GEOCODE_PATH = "/v1/geocode/search"
PLACES_PATH = "/v2/places"
DEFAULT_TIMEOUT_SECONDS = 30.0


class GeoapifyError(RuntimeError):
    """Raised when a Geoapify request cannot be completed."""


class GeoapifyClient:
    """Async Geoapify client for geocoding and place searches.

    The client can be used as an async context manager so the underlying
    ``httpx.AsyncClient`` is closed deterministically::

        async with GeoapifyClient() as client:
            data = await client.geocode("Eiffel Tower, Paris")
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = GEOAPIFY_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        client: httpx.AsyncClient | None = None,
        settings: Settings | None = None,
    ) -> None:
        resolved_settings = settings or get_settings()
        resolved_key = api_key or resolved_settings.geoapify_api_key
        if not resolved_key:
            raise GeoapifyError(
                "GEOAPIFY_API_KEY is not configured. "
                "Set it in the environment or `.env`."
            )

        self._api_key = resolved_key
        self._base_url = base_url
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None

    async def __aenter__(self) -> "GeoapifyClient":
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

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        query: dict[str, Any] = {"apiKey": self._api_key}
        query.update(params)

        client = self._get_client()
        try:
            response = await request_with_logging(
                client, "GET", f"{self._base_url}{path}", params=query
            )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise GeoapifyError("Geoapify request timed out.") from exc
        except httpx.HTTPStatusError as exc:
            raise GeoapifyError(
                f"Geoapify returned HTTP {exc.response.status_code}."
            ) from exc
        except httpx.HTTPError as exc:
            raise GeoapifyError(
                f"Geoapify request failed: {sanitize_text(str(exc))}"
            ) from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise GeoapifyError("Geoapify returned an invalid JSON response.") from exc

        if not isinstance(data, dict):
            raise GeoapifyError("Geoapify returned an unexpected response type.")

        error = data.get("error")
        if error:
            raise GeoapifyError(f"Geoapify error: {error}")

        return data

    async def geocode(self, address: str) -> dict[str, Any]:
        """Convert an address or place name into coordinates.

        Uses the Geoapify Geocoding API ``/v1/geocode/search`` endpoint.
        """
        return await self._get(GEOCODE_PATH, {"text": address})

    async def search_places(
        self,
        latitude: float,
        longitude: float,
        categories: str | list[str],
        radius: int,
    ) -> dict[str, Any]:
        """Search for places near coordinates using the Geoapify Places API.

        ``categories`` may be a single category or a list of categories, which
        are joined into a comma-separated string. ``radius`` is in meters and
        is applied as a circular filter around the given coordinates.
        """
        if isinstance(categories, list):
            categories = ",".join(categories)
        return await self._get(
            PLACES_PATH,
            {
                "categories": categories,
                "filter": f"circle:{longitude},{latitude},{radius}",
            },
        )
