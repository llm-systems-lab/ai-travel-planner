"""Asynchronous client for the OpenRouteService Directions and Matrix APIs.

See the official documentation:
- https://openrouteservice.org/dev/#/api-docs/v2/directions
- https://openrouteservice.org/dev/#/api-docs/v2/matrix
"""

from typing import Any

import httpx

from travel_agent.config import Settings, get_settings
from travel_agent.http_logging import request_with_logging, sanitize_text

OPENROUTESERVICE_BASE_URL = "https://api.heigit.org/openrouteservice"
DIRECTIONS_PATH = "/v2/directions/{profile}/json"
MATRIX_PATH = "/v2/matrix/{profile}"
DEFAULT_TIMEOUT_SECONDS = 30.0


class OpenRouteServiceError(RuntimeError):
    """Raised when an OpenRouteService request cannot be completed."""


class OpenRouteServiceClient:
    """Async OpenRouteService client for directions and distance matrices.

    The client can be used as an async context manager so the underlying
    ``httpx.AsyncClient`` is closed deterministically::

        async with OpenRouteServiceClient() as client:
            route = await client.get_directions([[8.68, 49.41], [8.69, 49.42]])
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = OPENROUTESERVICE_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        client: httpx.AsyncClient | None = None,
        settings: Settings | None = None,
    ) -> None:
        resolved_settings = settings or get_settings()
        resolved_key = api_key or resolved_settings.openrouteservice_api_key
        if not resolved_key:
            raise OpenRouteServiceError(
                "OPENROUTESERVICE_API_KEY is not configured. "
                "Set it in the environment or `.env`."
            )

        self._api_key = resolved_key
        self._base_url = base_url
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None

    async def __aenter__(self) -> "OpenRouteServiceClient":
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

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        client = self._get_client()
        try:
            response = await request_with_logging(
                client,
                "POST",
                f"{self._base_url}{path}",
                json=body,
                headers={"Authorization": self._api_key},
            )
            response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise OpenRouteServiceError("OpenRouteService request timed out.") from exc
        except httpx.HTTPStatusError as exc:
            raise OpenRouteServiceError(
                f"OpenRouteService returned HTTP {exc.response.status_code}."
            ) from exc
        except httpx.HTTPError as exc:
            raise OpenRouteServiceError(
                f"OpenRouteService request failed: {sanitize_text(str(exc))}"
            ) from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise OpenRouteServiceError(
                "OpenRouteService returned an invalid JSON response."
            ) from exc

        if not isinstance(data, dict):
            raise OpenRouteServiceError(
                "OpenRouteService returned an unexpected response type."
            )

        error = data.get("error")
        if error:
            message = error.get("message") if isinstance(error, dict) else error
            raise OpenRouteServiceError(f"OpenRouteService error: {message}")

        return data

    async def get_directions(
        self,
        coordinates: list[list[float]],
        profile: str = "driving-car",
        **params: Any,
    ) -> dict[str, Any]:
        """Retrieve a route between multiple coordinates.

        ``coordinates`` is a list of ``[longitude, latitude]`` pairs. Supported
        options (for example ``instructions``, ``preference`` or
        ``units``) can be passed as keyword arguments.
        """
        body: dict[str, Any] = {"coordinates": coordinates}
        body.update(params)
        return await self._post(DIRECTIONS_PATH.format(profile=profile), body)

    async def get_distance_matrix(
        self,
        locations: list[list[float]],
        profile: str = "driving-car",
        **params: Any,
    ) -> dict[str, Any]:
        """Calculate travel distances and durations between locations.

        ``locations`` is a list of ``[longitude, latitude]`` pairs. Supported
        options (for example ``metrics`` or ``sources``) can be passed as
        keyword arguments.
        """
        body: dict[str, Any] = {
            "locations": locations,
            "metrics": ["distance", "duration"],
        }
        body.update(params)
        return await self._post(MATRIX_PATH.format(profile=profile), body)
