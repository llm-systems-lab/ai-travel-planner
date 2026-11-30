"""Integration check for the MCPAdapter tool lifecycle.

Verifies, against the real installed ``langchain.mcp`` implementation (no mocks),
that tools produced by ``MCPAdapter.list_tools()`` remain callable after the
adapter's context manager has exited. The adapter builds each tool to re-enter
the client connection on every invocation, so the same behavior applies to the
stdio servers used in production.

An in-memory FastMCP server is used so the test needs no subprocess and makes no
external calls.
"""

from typing import Any

import pytest
from fastmcp import FastMCP
from fastmcp.client import Client
from langchain.mcp import MCPAdapter


@pytest.mark.asyncio
async def test_adapter_tool_is_callable_after_context_exit() -> None:
    server = FastMCP("lifecycle-echo")

    @server.tool()
    async def ping(text: str) -> str:
        return f"pong:{text}"

    client = Client(server)  # in-memory transport: no subprocess, no network

    async with MCPAdapter(client) as adapter:
        tools = await adapter.list_tools()

    # The adapter context has exited; the tool must reconnect to serve the call.
    tool = next(tool for tool in tools if tool.name == "ping")
    result: Any = await tool.ainvoke({"text": "x"})

    blocks = result[0] if isinstance(result, tuple) else result
    if isinstance(blocks, list):
        text = "".join(
            block.get("text", "") for block in blocks if isinstance(block, dict)
        )
    else:
        text = str(blocks)

    assert "pong:x" in text
