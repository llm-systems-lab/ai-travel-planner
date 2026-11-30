"""Tests for the Travel Notification MCP server."""

from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from mcp.server.mcpserver import Context

from travel_agent.integrations.telegram import TelegramError
from travel_agent.mcp_servers.travel_notification.server import (
    send_travel_plan,
    server,
)


class _FakeRequestContext:
    def __init__(self, client: Any) -> None:
        self.lifespan_context = client


class _FakeContext:
    def __init__(self, client: Any) -> None:
        self.request_context = _FakeRequestContext(client)


def _context(client: Any) -> Context[Any]:
    return cast("Context[Any]", _FakeContext(client))


def _sent_chunks(client: AsyncMock) -> list[str]:
    return [call.args[0] for call in client.send_message.await_args_list]


@pytest.mark.asyncio
async def test_tool_is_registered() -> None:
    names = {tool.name for tool in await server.list_tools()}

    assert names == {"send_travel_plan"}


@pytest.mark.asyncio
async def test_tool_schema_excludes_context() -> None:
    for tool in await server.list_tools():
        assert "ctx" not in tool.input_schema.get("properties", {})


@pytest.mark.asyncio
async def test_send_short_plan_sends_single_message() -> None:
    client = AsyncMock()
    client.send_message.return_value = {"ok": True}
    ctx = _context(client)

    result = await send_travel_plan(ctx=ctx, text="Trip plan", chat_id="chat-1")

    assert result == {"status": "sent", "parts": 1}
    client.send_message.assert_awaited_once_with(
        "Trip plan", "chat-1", parse_mode="HTML"
    )


@pytest.mark.asyncio
async def test_send_long_plan_splits_into_multiple_messages() -> None:
    client = AsyncMock()
    client.send_message.return_value = {"ok": True}
    ctx = _context(client)

    text = "A" * 5000
    result = await send_travel_plan(ctx=ctx, text=text, chat_id="chat-1")

    chunks = _sent_chunks(client)
    assert result == {"status": "sent", "parts": 2}
    assert len(chunks) == 2
    assert all(len(chunk) <= 4096 for chunk in chunks)
    assert "".join(chunks) == text


@pytest.mark.asyncio
async def test_split_prefers_newline_boundaries() -> None:
    client = AsyncMock()
    client.send_message.return_value = {"ok": True}
    ctx = _context(client)

    line = "X" * 100
    text = "\n".join([line] * 50)
    await send_travel_plan(ctx=ctx, text=text, chat_id="chat-1")

    chunks = _sent_chunks(client)
    assert len(chunks) >= 2
    assert all(len(chunk) <= 4096 for chunk in chunks)
    assert "\n".join(chunks) == text


@pytest.mark.asyncio
async def test_send_plan_error_is_wrapped() -> None:
    client = AsyncMock()
    client.send_message.side_effect = TelegramError(
        "Telegram request failed (HTTP 400): chat not found"
    )
    ctx = _context(client)

    with pytest.raises(RuntimeError, match="Failed to send travel plan"):
        await send_travel_plan(ctx=ctx, text="Trip plan", chat_id="chat-1")
