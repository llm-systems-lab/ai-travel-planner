"""Asynchronous client for the Telegram Bot API.

See the official documentation:
- https://core.telegram.org/bots/api#sendmessage
"""

from typing import Any

import httpx

from travel_agent.config import Settings, get_settings
from travel_agent.http_logging import request_with_logging

TELEGRAM_API_BASE_URL = "https://api.telegram.org"
DEFAULT_TIMEOUT_SECONDS = 30.0


class TelegramError(RuntimeError):
    """Raised when a Telegram Bot API request cannot be completed."""


class TelegramClient:
    """Async Telegram Bot API client.

    The client can be used as an async context manager so the underlying
    ``httpx.AsyncClient`` is closed deterministically::

        async with TelegramClient() as client:
            await client.send_message("Hello from the travel planner")
    """

    def __init__(
        self,
        bot_token: str | None = None,
        chat_id: str | None = None,
        *,
        base_url: str = TELEGRAM_API_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        client: httpx.AsyncClient | None = None,
        settings: Settings | None = None,
    ) -> None:
        resolved_settings = settings or get_settings()
        resolved_token = bot_token or resolved_settings.telegram_bot_token
        if not resolved_token:
            raise TelegramError(
                "TELEGRAM_BOT_TOKEN is not configured. "
                "Set it in the environment or `.env`."
            )

        self._bot_token = resolved_token
        self._chat_id = chat_id or resolved_settings.telegram_chat_id
        self._base_url = base_url
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None

    async def __aenter__(self) -> "TelegramClient":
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

    async def send_message(
        self,
        text: str,
        chat_id: str | None = None,
        *,
        parse_mode: str | None = None,
    ) -> dict[str, Any]:
        """Send a text message via the Telegram Bot API ``sendMessage`` method.

        Uses the configured ``TELEGRAM_CHAT_ID`` when ``chat_id`` is not given.
        Pass ``parse_mode`` (for example ``"HTML"``) to enable message
        formatting; when omitted the text is sent verbatim.
        """
        target_chat_id = chat_id or self._chat_id
        if not target_chat_id:
            raise TelegramError(
                "TELEGRAM_CHAT_ID is not configured. "
                "Set it in the environment or `.env`, or pass `chat_id`."
            )

        payload: dict[str, Any] = {"chat_id": target_chat_id, "text": text}
        if parse_mode is not None:
            payload["parse_mode"] = parse_mode

        url = f"{self._base_url}/bot{self._bot_token}/sendMessage"
        client = self._get_client()
        try:
            response = await request_with_logging(client, "POST", url, json=payload)
        except httpx.TimeoutException as exc:
            raise TelegramError("Telegram request timed out.") from exc
        except httpx.HTTPError as exc:
            raise TelegramError("Telegram request failed.") from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise TelegramError("Telegram returned an invalid JSON response.") from exc

        if not isinstance(data, dict):
            raise TelegramError("Telegram returned an unexpected response type.")

        if response.is_error or not data.get("ok"):
            description = data.get("description", "unknown error")
            raise TelegramError(
                f"Telegram request failed (HTTP {response.status_code}): {description}"
            )

        return data
