"""Shared HTTP logging helpers.

Third-party HTTP libraries log full request URLs (including query strings and
API keys) at ``INFO``/``DEBUG``, so their loggers are pinned to ``WARNING``.
Our own clients emit a single concise line per request that never contains the
URL, query parameters, credentials or bodies::

    HTTP GET geoapify.com/v2/places -> 200 (342 ms)
"""

import logging
import re
from time import perf_counter
from typing import Any
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger("travel_agent.http")

_URL_PATTERN = re.compile(r"https?://[^\s'\"]+")
# Telegram embeds the bot token in the URL path: /bot<id>:<token>/method.
_BOT_TOKEN_PATTERN = re.compile(r"bot[0-9]+:[A-Za-z0-9_-]+")
_REDACTED = "***"


def configure_http_logging() -> None:
    """Silence verbose request/response logging from httpx and httpcore."""
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def _configured_secrets() -> tuple[str, ...]:
    """Return the configured secret values that must never reach logs."""
    try:
        from travel_agent.config import get_settings

        settings = get_settings()
    except Exception:
        return ()
    values = (
        settings.openai_api_key,
        settings.anthropic_api_key,
        settings.google_api_key,
        settings.gemini_api_key,
        settings.serpapi_api_key,
        settings.geoapify_api_key,
        settings.openrouteservice_api_key,
        settings.infoplaza_api_key,
        settings.google_maps_api_key,
        settings.amadeus_api_key,
        settings.amadeus_api_secret,
        settings.telegram_bot_token,
        settings.telegram_chat_id,
    )
    return tuple(value for value in values if value and len(value) >= 4)


def redact(text: str) -> str:
    """Replace any configured secret value found in ``text`` with ``***``."""
    for secret in _configured_secrets():
        text = text.replace(secret, _REDACTED)
    return text


def safe_endpoint(url: str) -> str:
    """Return ``host/path`` for a URL, dropping scheme, query and userinfo.

    Bot tokens embedded in a path are redacted, and any configured secret value
    is removed as a safety net.
    """
    try:
        parts = urlsplit(url)
        endpoint = f"{parts.hostname or ''}{parts.path or ''}"
    except ValueError:
        endpoint = ""
    return redact(_BOT_TOKEN_PATTERN.sub("bot***", endpoint))


def sanitize_text(text: str) -> str:
    """Redact URLs and configured secrets from arbitrary text (e.g. errors)."""
    return redact(_URL_PATTERN.sub(lambda match: safe_endpoint(match.group(0)), text))


def log_http(
    method: str,
    endpoint: str,
    status_code: int | None,
    duration_ms: float,
    *,
    error: bool = False,
) -> None:
    """Log one request as ``HTTP METHOD host/path -> status (ms)``.

    ``endpoint`` must already be sanitized (see :func:`safe_endpoint`).
    """
    status = status_code if status_code is not None else "error"
    logger.log(
        logging.WARNING if error else logging.INFO,
        "HTTP %s %s -> %s (%.0f ms)",
        method.upper(),
        endpoint,
        status,
        duration_ms,
    )


async def request_with_logging(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    **kwargs: Any,
) -> httpx.Response:
    """Perform a request, log a sanitized summary, and re-raise transport errors.

    Only the method, sanitized host/path, status code and duration are logged;
    the URL, query parameters, headers and bodies are never logged.
    """
    start = perf_counter()
    endpoint = safe_endpoint(url)
    try:
        response = await client.request(method, url, **kwargs)
    except httpx.HTTPError:
        log_http(method, endpoint, None, _elapsed_ms(start), error=True)
        raise
    log_http(
        method,
        endpoint,
        response.status_code,
        _elapsed_ms(start),
        error=response.is_error,
    )
    return response


def _elapsed_ms(start: float) -> float:
    return (perf_counter() - start) * 1000.0
