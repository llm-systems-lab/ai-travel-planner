"""Tests for the Destination Agent (mocked; no Gemini or MCP calls)."""

from typing import Any

import pytest
from langchain_google_genai import ChatGoogleGenerativeAI

from travel_agent.agents import destination
from travel_agent.agents.destination import (
    EXPECTED_TOOL_NAMES,
    SYSTEM_PROMPT,
    TRAVEL_CONDITIONS_SERVER,
    TRAVEL_DISCOVERY_SERVER,
    DestinationResponse,
    build_conditions_mcp_config,
    build_discovery_mcp_config,
    build_gemini_model,
    create_destination_agent,
)
from travel_agent.config import Settings
from travel_agent.integrations.geoapify import MUSEUM_CATEGORY, SUPPORTED_CATEGORIES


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


DISCOVERY_TOOLS = [
    FakeTool("geocode"),
    FakeTool("search_places"),
    FakeTool("unexpected_discovery_tool"),
]
CONDITIONS_TOOLS = [
    FakeTool("get_weather_forecast"),
    FakeTool("unexpected_conditions_tool"),
]


def install_fake_adapters(
    monkeypatch: pytest.MonkeyPatch,
    tools_by_server: dict[str, list[FakeTool]],
    *,
    fail_servers: tuple[str, ...] = (),
) -> dict[str, Any]:
    captured: dict[str, Any] = {"entered": [], "exited": [], "targets": {}}

    class FakeAdapterContext:
        def __init__(self, target: Any) -> None:
            self._server = next(iter(target["mcpServers"]))
            captured["targets"][self._server] = target

        async def __aenter__(self) -> "FakeAdapterContext":
            captured["entered"].append(self._server)
            if self._server in fail_servers:
                raise RuntimeError(f"{self._server} connect failed")
            return self

        async def __aexit__(self, *exc_info: object) -> None:
            captured["exited"].append(self._server)

        async def list_tools(self) -> list[FakeTool]:
            return tools_by_server[self._server]

    monkeypatch.setattr(destination, "MCPAdapter", FakeAdapterContext)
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


def test_build_mcp_configs_target_both_servers() -> None:
    discovery = build_discovery_mcp_config()["mcpServers"][TRAVEL_DISCOVERY_SERVER]
    conditions = build_conditions_mcp_config()["mcpServers"][TRAVEL_CONDITIONS_SERVER]

    assert discovery["command"] == "uv"
    assert "--project" in discovery["args"]
    assert "--no-sync" in discovery["args"]
    assert "travel_agent.mcp_servers.travel_discovery.server" in discovery["args"]
    assert discovery["env"]["PYTHONPATH"] == str(destination.PROJECT_ROOT / "src")
    assert conditions["command"] == "uv"
    assert "--no-sync" in conditions["args"]
    assert "travel_agent.mcp_servers.travel_conditions.server" in conditions["args"]


def test_conditions_config_passes_infoplaza_key_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INFOPLAZA_API_KEY", "secret-weather-key")
    monkeypatch.setenv("GEOAPIFY_API_KEY", "secret-discovery-key")
    destination.get_settings.cache_clear()
    try:
        discovery = build_discovery_mcp_config()["mcpServers"][TRAVEL_DISCOVERY_SERVER]
        conditions = build_conditions_mcp_config()["mcpServers"][
            TRAVEL_CONDITIONS_SERVER
        ]
    finally:
        destination.get_settings.cache_clear()

    assert conditions["env"]["INFOPLAZA_API_KEY"] == "secret-weather-key"
    assert "INFOPLAZA_API_KEY" not in discovery["env"]


def test_expected_tool_names() -> None:
    assert set(EXPECTED_TOOL_NAMES) == {
        "geocode",
        "search_places",
        "get_weather_forecast",
    }


def test_system_prompt_uses_museum_category() -> None:
    assert MUSEUM_CATEGORY in SYSTEM_PROMPT


def test_system_prompt_lists_supported_categories_and_forbids_invention() -> None:
    for category in SUPPORTED_CATEGORIES:
        assert category in SYSTEM_PROMPT
    assert "never invent" in SYSTEM_PROMPT.lower()


@pytest.mark.asyncio
async def test_create_destination_agent_wires_tools_and_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = install_fake_adapters(
        monkeypatch,
        {
            TRAVEL_DISCOVERY_SERVER: DISCOVERY_TOOLS,
            TRAVEL_CONDITIONS_SERVER: CONDITIONS_TOOLS,
        },
    )
    sentinel_model = object()
    sentinel_agent = object()

    def fake_create_agent(
        model: Any,
        tools: Any = None,
        *,
        system_prompt: Any = None,
        response_format: Any = None,
        **kwargs: Any,
    ) -> Any:
        captured["model"] = model
        captured["tools"] = tools
        captured["system_prompt"] = system_prompt
        captured["response_format"] = response_format
        captured["extra_kwargs"] = kwargs
        captured["created_inside_context"] = bool(
            captured["entered"] and not captured["exited"]
        )
        return sentinel_agent

    monkeypatch.setattr(destination, "build_gemini_model", lambda: sentinel_model)
    monkeypatch.setattr(destination, "create_agent", fake_create_agent)

    agent, _adapters = await create_destination_agent()

    assert agent is sentinel_agent
    assert captured["model"] is sentinel_model
    assert [tool.name for tool in captured["tools"]] == list(EXPECTED_TOOL_NAMES)
    assert captured["system_prompt"] == SYSTEM_PROMPT
    assert captured["response_format"] is DestinationResponse
    assert "middleware" not in captured["extra_kwargs"]
    assert captured["created_inside_context"] is True
    assert sorted(captured["entered"]) == sorted(
        [TRAVEL_CONDITIONS_SERVER, TRAVEL_DISCOVERY_SERVER]
    )
    assert sorted(captured["exited"]) == sorted(
        [TRAVEL_CONDITIONS_SERVER, TRAVEL_DISCOVERY_SERVER]
    )


@pytest.mark.asyncio
async def test_create_destination_agent_missing_tool_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_fake_adapters(
        monkeypatch,
        {
            TRAVEL_DISCOVERY_SERVER: [FakeTool("geocode")],
            TRAVEL_CONDITIONS_SERVER: [FakeTool("get_weather_forecast")],
        },
    )
    monkeypatch.setattr(destination, "build_gemini_model", lambda: object())

    with pytest.raises(RuntimeError, match="missing expected tools"):
        await create_destination_agent()


@pytest.mark.asyncio
async def test_create_destination_agent_propagates_mcp_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_fake_adapters(
        monkeypatch,
        {
            TRAVEL_DISCOVERY_SERVER: DISCOVERY_TOOLS,
            TRAVEL_CONDITIONS_SERVER: CONDITIONS_TOOLS,
        },
        fail_servers=(TRAVEL_CONDITIONS_SERVER,),
    )
    monkeypatch.setattr(destination, "build_gemini_model", lambda: object())

    with pytest.raises(RuntimeError, match="connect failed"):
        await create_destination_agent()
