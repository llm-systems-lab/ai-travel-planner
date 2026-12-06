"""Asynchronous client for the Geoapify Geocoding and Places APIs.

See the official documentation:
- https://apidocs.geoapify.com/docs/geocoding/
- https://apidocs.geoapify.com/docs/places/
"""

from collections.abc import Sequence
from typing import Any

import httpx

from travel_agent.config import Settings, get_settings
from travel_agent.http_logging import request_with_logging, sanitize_text
from travel_agent.integrations.geoapify.categories import SUPPORTED_CATEGORIES

GEOAPIFY_BASE_URL = "https://api.geoapify.com"
GEOCODE_PATH = "/v1/geocode/search"
AUTOCOMPLETE_PATH = "/v1/geocode/autocomplete"
PLACES_PATH = "/v2/places"
PLACE_DETAILS_PATH = "/v2/place-details"
DEFAULT_TIMEOUT_SECONDS = 30.0

# Geoapify returns up to 20 places by default; the API accepts 1 through 500.
MIN_PLACES_LIMIT = 1
MAX_PLACES_LIMIT = 500

# Geoapify autocomplete accepts up to 100 results; the app caps city
# suggestions so the frontend dropdown stays small.
MIN_AUTOCOMPLETE_LIMIT = 1
MAX_AUTOCOMPLETE_LIMIT = 5
AUTOCOMPLETE_TYPE = "city"


class GeoapifyError(RuntimeError):
    """Raised when a Geoapify request cannot be completed."""


def _normalize_categories(categories: str | Sequence[str]) -> list[str]:
    """Split a category string or sequence into a clean list of categories."""
    if isinstance(categories, str):
        items = categories.split(",")
    else:
        items = list(categories)
    return [item.strip() for item in items if item.strip()]


def _validate_categories(categories: str | Sequence[str]) -> list[str]:
    """Return the requested categories, rejecting any the app does not support.

    Validation happens before any HTTP request, so an unsupported (for example
    LLM-invented) category never reaches Geoapify.
    """
    requested = _normalize_categories(categories)
    if not requested:
        raise GeoapifyError("No Geoapify categories were provided.")
    unsupported = [item for item in requested if item not in SUPPORTED_CATEGORIES]
    if unsupported:
        supported = ", ".join(sorted(SUPPORTED_CATEGORIES))
        raise GeoapifyError(
            f"Unsupported Geoapify categories: {', '.join(unsupported)}. "
            f"Supported categories: {supported}."
        )
    return requested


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

    async def autocomplete_cities(
        self, text: str, limit: int = MAX_AUTOCOMPLETE_LIMIT
    ) -> dict[str, Any]:
        """Autocomplete city and town names using Geoapify's Autocomplete API.

        Uses ``/v1/geocode/autocomplete`` with ``type=city`` so the provider
        returns cities and towns rather than street addresses or individual
        points of interest. An empty query is rejected before any request is
        made, and ``limit`` is clamped to the supported range so an out-of-range
        value is never sent.
        """
        resolved = text.strip()
        if not resolved:
            raise GeoapifyError("Geoapify autocomplete text is required.")
        resolved_limit = max(
            MIN_AUTOCOMPLETE_LIMIT, min(int(limit), MAX_AUTOCOMPLETE_LIMIT)
        )
        params: dict[str, Any] = {
            "text": resolved,
            "type": AUTOCOMPLETE_TYPE,
            "limit": resolved_limit,
        }
        return await self._get(AUTOCOMPLETE_PATH, params)

    async def search_places(
        self,
        latitude: float,
        longitude: float,
        categories: str | Sequence[str],
        radius: int,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Search for places near coordinates using the Geoapify Places API.

        ``categories`` may be a single category or a sequence of categories,
        which are joined into a comma-separated string. Only categories in the
        application allowlist are accepted; unsupported categories raise
        :class:`GeoapifyError` before any request is made. ``radius`` is in
        meters and is applied as a circular filter around the given coordinates.

        ``limit`` is the maximum number of results per page. When it is omitted
        Geoapify's own default (20) applies; when given it is clamped to the
        API's supported range (1 to 500) so an out-of-range value is never sent.
        """
        resolved = _validate_categories(categories)
        params: dict[str, Any] = {
            "categories": ",".join(resolved),
            "filter": f"circle:{longitude},{latitude},{radius}",
        }
        if limit is not None:
            params["limit"] = max(MIN_PLACES_LIMIT, min(int(limit), MAX_PLACES_LIMIT))
        return await self._get(PLACES_PATH, params)

    async def place_details(self, place_id: str) -> dict[str, Any]:
        """Fetch details for a single place by its Geoapify ``place_id``.

        Uses the Geoapify Place Details API ``/v2/place-details`` endpoint. An
        empty id is rejected before any request is made.
        """
        resolved = place_id.strip()
        if not resolved:
            raise GeoapifyError("A Geoapify place id is required.")
        return await self._get(PLACE_DETAILS_PATH, {"id": resolved})
