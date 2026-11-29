"""Tests for the Itinerary Agent (mocked; no Gemini or MCP calls)."""

from typing import Any

import pytest
from langchain_google_genai import ChatGoogleGenerativeAI

from travel_agent.agents import itinerary
from travel_agent.agents.itinerary import (
    EXPECTED_TOOL_NAMES,
    SYSTEM_PROMPT,
    TRAVEL_GEOGRAPHY_SERVER,
    ItineraryResponse,
    build_gemini_model,
    build_geography_mcp_config,
    create_itinerary_agent,
)
from travel_agent.config import Settings
from travel_agent.schemas import ItineraryDay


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

    monkeypatch.setattr(itinerary, "MCPAdapter", FakeAdapterContext)
    return captured


def test_build_gemini_model_uses_configured_settings() -> None:
    model = build_gemini_model(make_settings(gemini_model="gemini-x"))

    assert isinstance(model, ChatGoogleGenerativeAI)
    assert model.model == "gemini-x"


def test_build_gemini_model_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        build_gemini_model(make_settings(gemini_api_key=None, google_api_key=None))


def test_build_geography_mcp_config_targets_server() -> None:
    server = build_geography_mcp_config()["mcpServers"][TRAVEL_GEOGRAPHY_SERVER]

    assert server["command"] == "uv"
    assert "--project" in server["args"]
    assert "travel_agent.mcp_servers.travel_geography.server" in server["args"]
    assert server["env"]["PYTHONPATH"] == str(itinerary.PROJECT_ROOT / "src")


def test_expected_tool_names() -> None:
    assert set(EXPECTED_TOOL_NAMES) == {"get_directions", "get_distance_matrix"}


def test_itinerary_response_model_shape() -> None:
    response = ItineraryResponse(
        days=[ItineraryDay(date="2026-12-15", title="Arrival")]
    )

    assert response.notes == []
    assert response.days[0].activities == []


@pytest.mark.asyncio
async def test_create_itinerary_agent_wires_tools_prompt_and_response_format(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = [
        FakeTool("get_directions"),
        FakeTool("get_distance_matrix"),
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

    monkeypatch.setattr(itinerary, "build_gemini_model", lambda: sentinel_model)
    monkeypatch.setattr(itinerary, "create_agent", fake_create_agent)

    agent = await create_itinerary_agent()

    assert agent is sentinel_agent
    assert captured["model"] is sentinel_model
    assert [tool.name for tool in captured["tools"]] == list(EXPECTED_TOOL_NAMES)
    assert captured["system_prompt"] == SYSTEM_PROMPT
    assert captured["response_format"] is ItineraryResponse
    assert captured["created_inside_context"] is True
    assert captured["exited"] is True
    target = captured["target"]["mcpServers"][TRAVEL_GEOGRAPHY_SERVER]
    assert target["command"] == "uv"


@pytest.mark.asyncio
async def test_create_itinerary_agent_missing_tool_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_fake_adapter(monkeypatch, [FakeTool("get_directions")])
    monkeypatch.setattr(itinerary, "build_gemini_model", lambda: object())

    with pytest.raises(RuntimeError, match="missing expected tools"):
        await create_itinerary_agent()


@pytest.mark.asyncio
async def test_create_itinerary_agent_propagates_mcp_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_fake_adapter(monkeypatch, [], fail=True)
    monkeypatch.setattr(itinerary, "build_gemini_model", lambda: object())

    with pytest.raises(RuntimeError, match="mcp connect failed"):
        await create_itinerary_agent()
