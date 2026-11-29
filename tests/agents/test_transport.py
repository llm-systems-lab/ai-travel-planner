"""Tests for the Transport Agent (no Gemini or SerpApi calls)."""

from typing import Any

import pytest
from fastmcp.client.transports import StdioTransport
from langchain_google_genai import ChatGoogleGenerativeAI

from travel_agent.agents import transport
from travel_agent.agents.transport import (
    SYSTEM_PROMPT,
    TRAVEL_SEARCH_TOOL_NAMES,
    build_gemini_model,
    build_travel_search_transport,
    create_transport_agent,
    load_transport_tools,
)
from travel_agent.config import Settings


def make_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "google_api_key": "test-key",
        "gemini_model": "gemini-test",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


class FakeTool:
    def __init__(self, name: str) -> None:
        self.name = name


class FakeAdapter:
    def __init__(self, tools: list[FakeTool]) -> None:
        self._tools = tools

    async def list_tools(self) -> list[FakeTool]:
        return self._tools


def test_build_gemini_model_uses_configured_model_and_key() -> None:
    model = build_gemini_model(
        make_settings(gemini_model="gemini-test", google_api_key="test-key")
    )

    assert isinstance(model, ChatGoogleGenerativeAI)
    assert model.model == "gemini-test"


def test_build_gemini_model_requires_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    with pytest.raises(ValueError, match="GOOGLE_API_KEY"):
        build_gemini_model(make_settings(google_api_key=None))


def test_build_travel_search_transport_targets_the_server_from_project_root() -> None:
    transport_config = build_travel_search_transport()

    assert isinstance(transport_config, StdioTransport)
    assert transport_config.command == "uv"
    assert "travel_agent.mcp_servers.travel_search.server" in transport_config.args
    assert transport_config.cwd == str(transport.PROJECT_ROOT)
    assert transport_config.env is not None
    assert transport_config.env["PYTHONPATH"] == str(transport.PROJECT_ROOT / "src")


def test_travel_search_tool_names() -> None:
    assert set(TRAVEL_SEARCH_TOOL_NAMES) == {"search_flights", "search_hotels"}


@pytest.mark.asyncio
async def test_load_transport_tools_filters_to_the_two_tools() -> None:
    adapter = FakeAdapter(
        [FakeTool("search_flights"), FakeTool("search_hotels"), FakeTool("other")]
    )

    tools = await load_transport_tools(adapter)  # type: ignore[arg-type]

    assert sorted(tool.name for tool in tools) == ["search_flights", "search_hotels"]


@pytest.mark.asyncio
async def test_create_transport_agent_wires_model_tools_and_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}
    tools = [FakeTool("search_flights"), FakeTool("search_hotels")]
    sentinel_model = object()
    sentinel_agent = object()

    class FakeAdapterContext:
        def __init__(self, target: Any) -> None:
            captured["target"] = target

        async def __aenter__(self) -> "FakeAdapterContext":
            captured["entered"] = True
            return self

        async def __aexit__(self, *exc_info: object) -> None:
            captured["exited"] = True

        async def list_tools(self) -> list[FakeTool]:
            return tools

    def fake_create_agent(
        model: Any, tools: Any = None, *, system_prompt: Any = None
    ) -> Any:
        captured["model"] = model
        captured["tools"] = tools
        captured["system_prompt"] = system_prompt
        return sentinel_agent

    monkeypatch.setattr(transport, "MCPAdapter", FakeAdapterContext)
    monkeypatch.setattr(transport, "create_agent", fake_create_agent)
    monkeypatch.setattr(
        transport, "build_gemini_model", lambda settings=None: sentinel_model
    )

    async with create_transport_agent(make_settings()) as agent:
        assert agent is sentinel_agent

    assert captured["model"] is sentinel_model
    assert captured["tools"] == tools
    assert captured["system_prompt"] == SYSTEM_PROMPT
    assert captured["entered"] is True
    assert captured["exited"] is True


@pytest.mark.asyncio
async def test_create_transport_agent_propagates_mcp_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingAdapterContext:
        def __init__(self, target: Any) -> None: ...

        async def __aenter__(self) -> Any:
            raise RuntimeError("mcp connect failed")

        async def __aexit__(self, *exc_info: object) -> None: ...

    monkeypatch.setattr(transport, "MCPAdapter", FailingAdapterContext)
    monkeypatch.setattr(transport, "build_gemini_model", lambda settings=None: object())

    with pytest.raises(RuntimeError, match="mcp connect failed"):
        async with create_transport_agent(make_settings()):
            pass
