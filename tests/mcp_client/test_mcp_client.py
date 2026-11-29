"""Tests for the reusable MCP client."""

from typing import Any

import pytest
from mcp import StdioServerParameters
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

from travel_agent.mcp_client import client as client_module
from travel_agent.mcp_client.client import MCPClient, MCPClientError

SERVER_PARAMS = StdioServerParameters(
    command="uv", args=["run", "python", "-m", "example.server"]
)


class FakeAsyncContextManager:
    def __init__(
        self, value: Any, events: list[str], name: str, *, fail: bool = False
    ) -> None:
        self._value = value
        self._events = events
        self._name = name
        self._fail = fail

    async def __aenter__(self) -> Any:
        self._events.append(f"enter:{self._name}")
        if self._fail:
            raise RuntimeError(f"{self._name} failed to start")
        return self._value

    async def __aexit__(self, *exc_info: object) -> bool:
        self._events.append(f"exit:{self._name}")
        return False


class FakeSession:
    def __init__(
        self,
        events: list[str],
        *,
        fail_initialize: bool = False,
        tools: list[Tool] | None = None,
        call_result: CallToolResult | None = None,
    ) -> None:
        self._events = events
        self._fail_initialize = fail_initialize
        self._tools = tools or []
        self._call_result = call_result

    async def initialize(self) -> None:
        self._events.append("initialize")
        if self._fail_initialize:
            raise RuntimeError("initialize failed")

    async def list_tools(self) -> ListToolsResult:
        self._events.append("list_tools")
        return ListToolsResult(tools=self._tools)

    async def call_tool(self, name: str, arguments: Any = None) -> Any:
        self._events.append(f"call_tool:{name}")
        return self._call_result


def install_fakes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    events: list[str] | None = None,
    fail_connect: bool = False,
    fail_initialize: bool = False,
    tools: list[Tool] | None = None,
    call_result: CallToolResult | None = None,
) -> list[str]:
    recorded = events if events is not None else []
    session = FakeSession(
        recorded,
        fail_initialize=fail_initialize,
        tools=tools,
        call_result=call_result,
    )

    def fake_stdio_client(params: StdioServerParameters) -> FakeAsyncContextManager:
        return FakeAsyncContextManager(
            ("read", "write"), recorded, "stdio", fail=fail_connect
        )

    def fake_client_session(read: Any, write: Any) -> FakeAsyncContextManager:
        return FakeAsyncContextManager(session, recorded, "session")

    monkeypatch.setattr(client_module, "stdio_client", fake_stdio_client)
    monkeypatch.setattr(client_module, "ClientSession", fake_client_session)
    return recorded


@pytest.mark.asyncio
async def test_connect_initializes_session(monkeypatch: pytest.MonkeyPatch) -> None:
    events = install_fakes(monkeypatch)

    async with MCPClient(SERVER_PARAMS) as client:
        assert client is not None

    assert events == [
        "enter:stdio",
        "enter:session",
        "initialize",
        "exit:session",
        "exit:stdio",
    ]


@pytest.mark.asyncio
async def test_list_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    tools = [Tool(name="search_flights", input_schema={"type": "object"})]
    install_fakes(monkeypatch, tools=tools)

    async with MCPClient(SERVER_PARAMS) as client:
        result = await client.list_tools()

    assert [tool.name for tool in result] == ["search_flights"]


@pytest.mark.asyncio
async def test_call_tool_success(monkeypatch: pytest.MonkeyPatch) -> None:
    call_result = CallToolResult(
        content=[TextContent(type="text", text="ok")], is_error=False
    )
    events = install_fakes(monkeypatch, call_result=call_result)

    async with MCPClient(SERVER_PARAMS) as client:
        result = await client.call_tool("search_flights", {"departure_id": "WAW"})

    assert result is call_result
    assert "call_tool:search_flights" in events


@pytest.mark.asyncio
async def test_call_tool_error_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    call_result = CallToolResult(
        content=[TextContent(type="text", text="flight search failed")],
        is_error=True,
    )
    install_fakes(monkeypatch, call_result=call_result)

    async with MCPClient(SERVER_PARAMS) as client:
        with pytest.raises(MCPClientError, match="flight search failed"):
            await client.call_tool("search_flights", {})


@pytest.mark.asyncio
async def test_context_manager_closes_resources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = install_fakes(monkeypatch)

    async with MCPClient(SERVER_PARAMS):
        pass

    assert events[-2:] == ["exit:session", "exit:stdio"]


@pytest.mark.asyncio
async def test_cleanup_on_initialize_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    events = install_fakes(monkeypatch, fail_initialize=True)
    client = MCPClient(SERVER_PARAMS)

    with pytest.raises(MCPClientError, match="Failed to connect"):
        await client.connect()

    assert events == [
        "enter:stdio",
        "enter:session",
        "initialize",
        "exit:session",
        "exit:stdio",
    ]


@pytest.mark.asyncio
async def test_cleanup_on_connect_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    events = install_fakes(monkeypatch, fail_connect=True)
    client = MCPClient(SERVER_PARAMS)

    with pytest.raises(MCPClientError, match="Failed to connect"):
        await client.connect()

    assert events == ["enter:stdio"]


@pytest.mark.asyncio
async def test_call_tool_before_connect_raises() -> None:
    client = MCPClient(SERVER_PARAMS)

    with pytest.raises(MCPClientError, match="not connected"):
        await client.call_tool("search_flights", {})


@pytest.mark.asyncio
async def test_list_tools_before_connect_raises() -> None:
    client = MCPClient(SERVER_PARAMS)

    with pytest.raises(MCPClientError, match="not connected"):
        await client.list_tools()


@pytest.mark.asyncio
async def test_aclose_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    events = install_fakes(monkeypatch)
    client = MCPClient(SERVER_PARAMS)
    await client.connect()

    await client.aclose()
    await client.aclose()

    assert events.count("exit:stdio") == 1
