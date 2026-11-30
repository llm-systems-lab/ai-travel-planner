"""Tests for the Telegram Bot API integration."""

import json
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest

from travel_agent.config import Settings
from travel_agent.integrations.telegram import TelegramClient, TelegramError

Handler = Callable[[httpx.Request], httpx.Response]


def build_settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **overrides)


@asynccontextmanager
async def make_client(
    handler: Handler, settings: Settings
) -> AsyncGenerator[TelegramClient]:
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        yield TelegramClient(client=http_client, settings=settings)


@pytest.mark.asyncio
async def test_send_message_success() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 42}})

    settings = build_settings(
        telegram_bot_token="test-token", telegram_chat_id="configured-chat"
    )
    async with make_client(handler, settings) as client:
        result = await client.send_message("Hello", chat_id="explicit-chat")

    assert result == {"ok": True, "result": {"message_id": 42}}
    assert captured["method"] == "POST"
    assert captured["path"] == "/bottest-token/sendMessage"
    assert captured["body"] == {"chat_id": "explicit-chat", "text": "Hello"}


@pytest.mark.asyncio
async def test_send_message_uses_configured_chat_id_by_default() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True})

    settings = build_settings(
        telegram_bot_token="test-token", telegram_chat_id="configured-chat"
    )
    async with make_client(handler, settings) as client:
        await client.send_message("Hello")

    assert captured["body"] == {"chat_id": "configured-chat", "text": "Hello"}


@pytest.mark.asyncio
async def test_send_message_explicit_chat_id_overrides_configured() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True})

    settings = build_settings(
        telegram_bot_token="test-token", telegram_chat_id="configured-chat"
    )
    async with make_client(handler, settings) as client:
        await client.send_message("Hello", chat_id="explicit-chat")

    assert captured["body"] == {"chat_id": "explicit-chat", "text": "Hello"}


@pytest.mark.asyncio
async def test_ok_false_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "ok": False,
                "error_code": 400,
                "description": "Bad Request: chat not found",
            },
        )

    settings = build_settings(
        telegram_bot_token="test-token", telegram_chat_id="configured-chat"
    )
    async with make_client(handler, settings) as client:
        with pytest.raises(TelegramError, match="chat not found"):
            await client.send_message("Hello")


@pytest.mark.asyncio
async def test_http_error_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            500, json={"ok": False, "description": "Internal Server Error"}
        )

    settings = build_settings(
        telegram_bot_token="test-token", telegram_chat_id="configured-chat"
    )
    async with make_client(handler, settings) as client:
        with pytest.raises(TelegramError, match="Internal Server Error"):
            await client.send_message("Hello")


@pytest.mark.asyncio
async def test_timeout_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out")

    settings = build_settings(
        telegram_bot_token="test-token", telegram_chat_id="configured-chat"
    )
    async with make_client(handler, settings) as client:
        with pytest.raises(TelegramError):
            await client.send_message("Hello")


def test_missing_bot_token_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)

    with pytest.raises(TelegramError, match="TELEGRAM_BOT_TOKEN"):
        TelegramClient(settings=build_settings(telegram_chat_id="configured-chat"))


@pytest.mark.asyncio
async def test_missing_chat_id_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    settings = build_settings(telegram_bot_token="test-token")
    async with make_client(handler, settings) as client:
        with pytest.raises(TelegramError, match="TELEGRAM_CHAT_ID"):
            await client.send_message("Hello")


@pytest.mark.asyncio
async def test_send_message_includes_parse_mode() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    settings = build_settings(
        telegram_bot_token="test-token", telegram_chat_id="configured-chat"
    )
    async with make_client(handler, settings) as client:
        await client.send_message("Hello", parse_mode="HTML")

    assert captured["parse_mode"] == "HTML"


@pytest.mark.asyncio
async def test_send_message_omits_parse_mode_by_default() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    settings = build_settings(
        telegram_bot_token="test-token", telegram_chat_id="configured-chat"
    )
    async with make_client(handler, settings) as client:
        await client.send_message("Hello")

    assert "parse_mode" not in captured
