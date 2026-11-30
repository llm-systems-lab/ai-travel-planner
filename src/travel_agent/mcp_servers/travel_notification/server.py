"""Travel Notification MCP server exposing a Telegram delivery tool.

The server reuses the existing :class:`TelegramClient` and shares a single
client for the whole server lifetime via a lifespan context manager.

Run with stdio transport::

    uv run python -m travel_agent.mcp_servers.travel_notification.server
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from travel_agent.integrations.telegram import TelegramClient, TelegramError

TELEGRAM_MAX_MESSAGE_LENGTH = 4096


@asynccontextmanager
async def _lifespan(_server: MCPServer) -> AsyncGenerator[TelegramClient]:
    """Provide a single shared ``TelegramClient`` for the server's lifetime."""
    async with TelegramClient() as client:
        yield client


server = MCPServer("travel-notification", lifespan=_lifespan)


def _client(ctx: Context[TelegramClient]) -> TelegramClient:
    return ctx.request_context.lifespan_context


def _split_message(text: str, limit: int = TELEGRAM_MAX_MESSAGE_LENGTH) -> list[str]:
    """Split ``text`` into chunks no longer than ``limit`` characters.

    Prefers to break on newlines so a travel plan stays readable.
    """
    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    remaining = text
    while len(remaining) > limit:
        split_at = remaining.rfind("\n", 0, limit + 1)
        if split_at <= 0:
            split_at = limit
        chunks.append(remaining[:split_at])
        remaining = remaining[split_at:].lstrip("\n")

    if remaining:
        chunks.append(remaining)
    return chunks


@server.tool()
async def send_travel_plan(
    ctx: Context[TelegramClient],
    text: str,
    chat_id: str,
) -> dict[str, Any]:
    """Send a formatted travel plan to the given Telegram ``chat_id``.

    The bot token comes from server-side configuration (never the caller), while
    the recipient is passed explicitly per request. Plans longer than Telegram's
    4096-character message limit are split into multiple messages. Returns a
    success result with the number of messages sent.
    """
    client = _client(ctx)
    chunks = _split_message(text)
    try:
        for chunk in chunks:
            await client.send_message(chunk, chat_id, parse_mode="HTML")
    except TelegramError as exc:
        raise RuntimeError(f"Failed to send travel plan: {exc}") from exc

    return {"status": "sent", "parts": len(chunks)}


def main() -> None:
    """Run the server using stdio transport."""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
