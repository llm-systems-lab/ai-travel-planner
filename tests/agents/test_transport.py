"""Tests for the Transport Agent (mocked; no Gemini or SerpApi calls)."""

from typing import Any

import pytest
from langchain_google_genai import ChatGoogleGenerativeAI

from travel_agent.agents import transport
from travel_agent.agents.transport import (
    EXPECTED_TOOL_NAMES,
    SYSTEM_PROMPT,
    TransportResponse,
    build_gemini_model,
    build_mcp_config,
    create_transport_agent,
)
from travel_agent.config import Settings


def make_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "gemini_api_key": "test-key",
        "gemini_model": "gemini-3.5-flash-lite",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


class FakeTool:
    def __init__(self, name: str) -> None:
        self.name = name


def install_fake_adapter(
    monkeypatch: pytest.MonkeyPatch,
    tools: list[FakeTool],
    *,
    fail: bool = False,
) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    class FakeAdapterContext:
        def __init__(self, target: Any) -> None:
            captured["target"] = target

        async def __aenter__(self) -> "FakeAdapterContext":
            captured["entered"] = True
            if fail:
                raise RuntimeError("mcp connect failed")
            return self

        async def __aexit__(self, *exc_info: object) -> None:
            captured["exited"] = True

        async def list_tools(self) -> list[FakeTool]:
            return tools

    monkeypatch.setattr(transport, "MCPAdapter", FakeAdapterContext)
    return captured


def test_build_gemini_model_uses_configured_settings() -> None:
    model = build_gemini_model(
        make_settings(gemini_model="gemini-x", gemini_api_key="test-key")
    )

    assert isinstance(model, ChatGoogleGenerativeAI)
    assert model.model == "gemini-x"


def test_build_gemini_model_falls_back_to_google_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    model = build_gemini_model(make_settings(gemini_api_key=None, google_api_key="g"))

    assert isinstance(model, ChatGoogleGenerativeAI)


def test_build_gemini_model_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        build_gemini_model(make_settings(gemini_api_key=None, google_api_key=None))


def test_build_mcp_config_targets_travel_search() -> None:
    config = build_mcp_config()
    server = config["mcpServers"]["travel-search"]

    assert server["command"] == "uv"
    assert "--project" in server["args"]
    assert "travel_agent.mcp_servers.travel_search.server" in server["args"]
    assert server["env"]["PYTHONPATH"] == str(transport.PROJECT_ROOT / "src")


def test_expected_tool_names() -> None:
    assert set(EXPECTED_TOOL_NAMES) == {"search_flights", "search_hotels"}


@pytest.mark.asyncio
async def test_create_transport_agent_wires_config_model_tools_and_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = [
        FakeTool("search_flights"),
        FakeTool("search_hotels"),
        FakeTool("unexpected_tool"),
    ]
    captured = install_fake_adapter(monkeypatch, tools)
    sentinel_model = object()
    sentinel_agent = object()

    def fake_create_agent(
        model: Any,
        tools: Any = None,
        *,
        system_prompt: Any = None,
        response_format: Any = None,
    ) -> Any:
        captured["model"] = model
        captured["tools"] = tools
        captured["system_prompt"] = system_prompt
        captured["response_format"] = response_format
        captured["created_inside_context"] = bool(
            captured.get("entered") and not captured.get("exited")
        )
        return sentinel_agent

    monkeypatch.setattr(transport, "build_gemini_model", lambda: sentinel_model)
    monkeypatch.setattr(transport, "create_agent", fake_create_agent)

    agent = await create_transport_agent()

    assert agent is sentinel_agent
    assert captured["model"] is sentinel_model
    assert [tool.name for tool in captured["tools"]] == [
        "search_flights",
        "search_hotels",
    ]
    assert captured["system_prompt"] == SYSTEM_PROMPT
    assert captured["response_format"] is TransportResponse
    assert captured["created_inside_context"] is True
    assert captured["exited"] is True
    assert captured["target"]["mcpServers"]["travel-search"]["command"] == "uv"


@pytest.mark.asyncio
async def test_create_transport_agent_missing_tool_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_fake_adapter(monkeypatch, [FakeTool("search_flights")])
    monkeypatch.setattr(transport, "build_gemini_model", lambda: object())

    with pytest.raises(RuntimeError, match="missing expected tools"):
        await create_transport_agent()


@pytest.mark.asyncio
async def test_create_transport_agent_propagates_mcp_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_fake_adapter(monkeypatch, [], fail=True)
    monkeypatch.setattr(transport, "build_gemini_model", lambda: object())

    with pytest.raises(RuntimeError, match="mcp connect failed"):
        await create_transport_agent()
