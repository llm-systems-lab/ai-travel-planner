"""Reusable async MCP client for connecting to local stdio MCP servers."""

from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, TextContent, Tool


class MCPClientError(RuntimeError):
    """Raised when an MCP client operation cannot be completed."""


def _describe_error(result: CallToolResult) -> str:
    """Build a readable message from an error tool result's text content."""
    parts = [item.text for item in result.content if isinstance(item, TextContent)]
    return "; ".join(parts) if parts else "unknown MCP tool error"


class MCPClient:
    """Async MCP client for a single stdio MCP server.

    The server subprocess is started on :meth:`connect` and stopped on
    :meth:`aclose`. Use it as an async context manager::

        async with MCPClient(server_params) as client:
            tools = await client.list_tools()
            result = await client.call_tool("search_flights", {"departure_id": "WAW"})
    """

    def __init__(self, server_params: StdioServerParameters) -> None:
        self._server_params = server_params
        self._exit_stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None

    async def __aenter__(self) -> "MCPClient":
        await self.connect()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def connect(self) -> None:
        """Start the server subprocess and initialize the MCP session."""
        if self._session is not None:
            return

        stack = AsyncExitStack()
        try:
            read, write = await stack.enter_async_context(
                stdio_client(self._server_params)
            )
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
        except Exception as exc:
            await stack.aclose()
            raise MCPClientError(f"Failed to connect to MCP server: {exc}") from exc

        self._exit_stack = stack
        self._session = session

    async def aclose(self) -> None:
        """Close the MCP session and stop the server subprocess."""
        if self._exit_stack is not None:
            await self._exit_stack.aclose()
            self._exit_stack = None
            self._session = None

    def _require_session(self) -> ClientSession:
        if self._session is None:
            raise MCPClientError("MCP client is not connected.")
        return self._session

    async def list_tools(self) -> list[Tool]:
        """Return the tools exposed by the connected MCP server."""
        session = self._require_session()
        try:
            result = await session.list_tools()
        except Exception as exc:
            raise MCPClientError(f"Failed to list MCP tools: {exc}") from exc
        return result.tools

    async def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> CallToolResult:
        """Call an MCP tool by name and return its result.

        Raises :class:`MCPClientError` if the server reports the call as an
        error (``CallToolResult.is_error``) or returns an unexpected type.
        """
        session = self._require_session()
        try:
            result = await session.call_tool(name, arguments or {})
        except Exception as exc:
            raise MCPClientError(f"Failed to call MCP tool '{name}': {exc}") from exc

        if not isinstance(result, CallToolResult):
            raise MCPClientError(
                f"MCP tool '{name}' returned an unexpected result type."
            )

        if result.is_error:
            raise MCPClientError(f"MCP tool '{name}' failed: {_describe_error(result)}")

        return result
