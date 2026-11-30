"""Tests for the shared HTTP logging helpers and client log output.

Fake credentials are used throughout; assertions never print a secret value.
"""

import logging

import httpx
import pytest

from travel_agent import http_logging
from travel_agent.integrations.serpapi import SerpApiClient
from travel_agent.integrations.telegram import TelegramClient

FAKE_SERPAPI_KEY = "fake-serpapi-key-123"
FAKE_BOT_TOKEN = "123456:FAKE-telegram-token"


def _leaks(text: str, *secrets: str) -> bool:
    """Return True if any secret value appears in ``text``."""
    return any(secret in text for secret in secrets)


def test_configure_http_logging_sets_warning() -> None:
    http_logging.configure_http_logging()

    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING


def test_safe_endpoint_strips_query_and_userinfo() -> None:
    endpoint = http_logging.safe_endpoint(
        "https://user:pass@api.geoapify.com/v2/places?apiKey=SECRET&limit=5"
    )

    assert endpoint == "api.geoapify.com/v2/places"
    assert not _leaks(endpoint, "SECRET", "pass")


def test_safe_endpoint_redacts_telegram_bot_token() -> None:
    endpoint = http_logging.safe_endpoint(
        f"https://api.telegram.org/bot{FAKE_BOT_TOKEN}/sendMessage"
    )

    assert endpoint == "api.telegram.org/bot***/sendMessage"
    assert not _leaks(endpoint, FAKE_BOT_TOKEN)


def test_sanitize_text_redacts_urls() -> None:
    text = http_logging.sanitize_text(
        f"request failed for https://serpapi.com/search?api_key={FAKE_SERPAPI_KEY}"
    )

    assert "serpapi.com/search" in text
    assert not _leaks(text, FAKE_SERPAPI_KEY, "api_key")


@pytest.mark.asyncio
async def test_request_with_logging_logs_summary(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        with caplog.at_level(logging.INFO, logger="travel_agent.http"):
            await http_logging.request_with_logging(
                client, "GET", "https://api.geoapify.com/v2/places?apiKey=SECRET"
            )

    assert "HTTP GET api.geoapify.com/v2/places -> 200" in caplog.text
    assert "ms)" in caplog.text
    assert not _leaks(caplog.text, "SECRET")


@pytest.mark.asyncio
async def test_request_with_logging_logs_error_without_url(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        with caplog.at_level(logging.INFO, logger="travel_agent.http"):
            with pytest.raises(httpx.ConnectError):
                await http_logging.request_with_logging(
                    client, "GET", "https://api.geoapify.com/v2/places?apiKey=SECRET"
                )

    assert "HTTP GET api.geoapify.com/v2/places -> error" in caplog.text
    assert not _leaks(caplog.text, "SECRET", "apiKey")


@pytest.mark.asyncio
async def test_serpapi_log_omits_query_and_api_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"best_flights": []})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = SerpApiClient(api_key=FAKE_SERPAPI_KEY, client=http_client)
        with caplog.at_level(logging.INFO, logger="travel_agent.http"):
            await client.search_flights(
                departure_id="CDG",
                arrival_id="AUS",
                outbound_date="2026-01-01",
            )

    assert "HTTP GET serpapi.com/search -> 200" in caplog.text
    assert not _leaks(caplog.text, FAKE_SERPAPI_KEY, "api_key", "departure_id")


@pytest.mark.asyncio
async def test_telegram_log_omits_bot_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = TelegramClient(
            bot_token=FAKE_BOT_TOKEN, chat_id="123", client=http_client
        )
        with caplog.at_level(logging.INFO, logger="travel_agent.http"):
            await client.send_message("hello")

    assert "HTTP POST api.telegram.org/bot***/sendMessage -> 200" in caplog.text
    assert not _leaks(caplog.text, FAKE_BOT_TOKEN)
