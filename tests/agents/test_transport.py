"""Tests for the Transport Agent (mocked; no Gemini or SerpApi calls)."""

from typing import Any

import pytest
from langchain.agents.middleware.types import ModelRequest
from langchain_core.messages import HumanMessage, ToolMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from travel_agent.agents import transport
from travel_agent.agents.transport import (
    EXPECTED_TOOL_NAMES,
    SYSTEM_PROMPT,
    RequireResearchToolsMiddleware,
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
    assert "--no-sync" in server["args"]
    assert "travel_agent.mcp_servers.travel_search.server" in server["args"]
    assert server["env"]["PYTHONPATH"] == str(transport.PROJECT_ROOT / "src")


def test_build_mcp_config_includes_travel_discovery() -> None:
    config = build_mcp_config()
    discovery = config["mcpServers"]["travel-discovery"]

    assert discovery["command"] == "uv"
    assert "--no-sync" in discovery["args"]
    assert "travel_agent.mcp_servers.travel_discovery.server" in discovery["args"]
    assert discovery["env"]["PYTHONPATH"] == str(transport.PROJECT_ROOT / "src")


def test_expected_tool_names() -> None:
    assert set(EXPECTED_TOOL_NAMES) == {
        "travel-discovery_geocode",
        "travel-discovery_search_airports",
        "travel-search_search_flights",
        "travel-search_search_hotels",
    }


def test_system_prompt_describes_airport_discovery_workflow() -> None:
    lowered = SYSTEM_PROMPT.lower()
    assert "travel-discovery_geocode" in lowered
    assert "travel-discovery_search_airports" in lowered
    assert "travel-search_search_flights" in lowered
    assert "travel-search_search_hotels" in lowered
    assert "geocode the origin city" in lowered
    assert "geocode the destination city" in lowered
    assert "iata_codes" in lowered
    assert "commas for `departure_id`" in lowered
    assert "commas for `arrival_id`" in lowered
    # Airport discovery failure must not block the hotel search.
    assert "continue with the hotel search" in lowered


@pytest.mark.asyncio
async def test_create_transport_agent_wires_config_model_tools_and_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = [
        FakeTool("travel-discovery_geocode"),
        FakeTool("travel-discovery_search_airports"),
        FakeTool("travel-search_search_flights"),
        FakeTool("travel-search_search_hotels"),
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
        middleware: Any = None,
    ) -> Any:
        captured["model"] = model
        captured["tools"] = tools
        captured["system_prompt"] = system_prompt
        captured["response_format"] = response_format
        captured["middleware"] = middleware
        captured["created_inside_context"] = bool(
            captured.get("entered") and not captured.get("exited")
        )
        return sentinel_agent

    monkeypatch.setattr(transport, "build_gemini_model", lambda: sentinel_model)
    monkeypatch.setattr(transport, "create_agent", fake_create_agent)

    agent, _adapters = await create_transport_agent()

    assert agent is sentinel_agent
    assert captured["model"] is sentinel_model
    assert [tool.name for tool in captured["tools"]] == [
        "travel-discovery_geocode",
        "travel-discovery_search_airports",
        "travel-search_search_flights",
        "travel-search_search_hotels",
    ]
    assert captured["system_prompt"] == SYSTEM_PROMPT
    assert captured["response_format"] is TransportResponse
    assert len(captured["middleware"]) == 1
    assert isinstance(captured["middleware"][0], RequireResearchToolsMiddleware)
    assert captured["created_inside_context"] is True
    assert captured["exited"] is True
    assert captured["target"]["mcpServers"]["travel-search"]["command"] == "uv"


@pytest.mark.asyncio
async def test_create_transport_agent_missing_tool_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_fake_adapter(monkeypatch, [FakeTool("travel-search_search_flights")])
    monkeypatch.setattr(transport, "build_gemini_model", lambda: object())

    with pytest.raises(RuntimeError, match="missing expected tools") as excinfo:
        await create_transport_agent()

    message = str(excinfo.value)
    assert "travel-discovery_geocode" in message
    assert "travel-discovery_search_airports" in message
    assert "travel-search_search_hotels" in message


@pytest.mark.asyncio
async def test_create_transport_agent_accepts_prefixed_tool_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = [
        FakeTool("travel-discovery_geocode"),
        FakeTool("travel-discovery_search_airports"),
        FakeTool("travel-search_search_flights"),
        FakeTool("travel-search_search_hotels"),
    ]
    install_fake_adapter(monkeypatch, tools)
    monkeypatch.setattr(transport, "build_gemini_model", lambda: object())
    monkeypatch.setattr(transport, "create_agent", lambda *a, **k: object())

    agent, _adapters = await create_transport_agent()
    assert agent is not None


@pytest.mark.asyncio
async def test_create_transport_agent_propagates_mcp_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    install_fake_adapter(monkeypatch, [], fail=True)
    monkeypatch.setattr(transport, "build_gemini_model", lambda: object())

    with pytest.raises(RuntimeError, match="mcp connect failed"):
        await create_transport_agent()


@pytest.mark.asyncio
async def test_flight_tool_logging_wraps_and_delegates(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from langchain_core.tools import StructuredTool

    calls: list[dict[str, Any]] = []

    async def fake_search_flights(**kwargs: Any) -> str:
        calls.append(kwargs)
        return "ok"

    tool = StructuredTool.from_function(
        coroutine=fake_search_flights,
        name=transport.FLIGHT_TOOL_NAME,
        description="fake",
    )
    wrapped = transport._with_flight_logging(tool)

    with caplog.at_level("INFO", logger="travel_agent.agents.transport"):
        result = await wrapped.coroutine(  # type: ignore[union-attr]
            departure_id="WAW",
            arrival_id="LHR",
            outbound_date="2026-12-15",
            return_date="2026-12-18",
        )

    assert result == "ok"
    assert calls == [
        {
            "departure_id": "WAW",
            "arrival_id": "LHR",
            "outbound_date": "2026-12-15",
            "return_date": "2026-12-18",
        }
    ]
    messages = [record.getMessage() for record in caplog.records]
    assert any(
        "departure_id=WAW" in message
        and "arrival_id=LHR" in message
        and "trip_type=round_trip" in message
        for message in messages
    )


def test_flight_tool_logging_leaves_other_tools_unchanged() -> None:
    class FakeTool:
        name = "travel-search_search_hotels"
        coroutine = object()

    tool = FakeTool()

    assert transport._with_flight_logging(tool) is tool


@pytest.mark.asyncio
async def test_forced_currency_is_injected_when_omitted() -> None:
    from langchain_core.tools import StructuredTool

    calls: list[dict[str, Any]] = []

    async def fake_search_flights(**kwargs: Any) -> str:
        calls.append(kwargs)
        return "ok"

    tool = StructuredTool.from_function(
        coroutine=fake_search_flights,
        name=transport.FLIGHT_TOOL_NAME,
        description="fake",
    )
    wrapped = transport._with_forced_currency(tool, "PLN")

    await wrapped.coroutine(departure_id="WAW", arrival_id="LHR")  # type: ignore[union-attr]

    assert calls == [{"departure_id": "WAW", "arrival_id": "LHR", "currency": "PLN"}]


@pytest.mark.asyncio
async def test_forced_currency_overrides_llm_argument() -> None:
    from langchain_core.tools import StructuredTool

    calls: list[dict[str, Any]] = []

    async def fake_search_flights(**kwargs: Any) -> str:
        calls.append(kwargs)
        return "ok"

    tool = StructuredTool.from_function(
        coroutine=fake_search_flights,
        name=transport.FLIGHT_TOOL_NAME,
        description="fake",
    )
    wrapped = transport._with_forced_currency(tool, "PLN")

    await wrapped.coroutine(  # type: ignore[union-attr]
        departure_id="WAW", arrival_id="LHR", currency="USD"
    )

    assert calls[0]["currency"] == "PLN"


@pytest.mark.asyncio
async def test_forced_currency_applies_to_hotel_tool() -> None:
    from langchain_core.tools import StructuredTool

    calls: list[dict[str, Any]] = []

    async def fake_search_hotels(**kwargs: Any) -> str:
        calls.append(kwargs)
        return "ok"

    tool = StructuredTool.from_function(
        coroutine=fake_search_hotels,
        name=transport.HOTEL_TOOL_NAME,
        description="fake",
    )
    wrapped = transport._with_forced_currency(tool, "EUR")

    await wrapped.coroutine(q="hotels in Paris")  # type: ignore[union-attr]

    assert calls == [{"q": "hotels in Paris", "currency": "EUR"}]


def test_forced_currency_leaves_other_tools_unchanged() -> None:
    class FakeTool:
        name = "travel-discovery_geocode"
        coroutine = object()

    tool = FakeTool()

    assert transport._with_forced_currency(tool, "PLN") is tool


def test_forced_currency_none_is_a_noop() -> None:
    class FakeTool:
        name = transport.FLIGHT_TOOL_NAME
        coroutine = object()

    tool = FakeTool()

    assert transport._with_forced_currency(tool, None) is tool


def test_system_prompt_delegates_return_retrieval_to_tool() -> None:
    lowered = SYSTEM_PROMPT.lower()
    assert "automatically" in lowered
    assert "do not handle" in lowered and "departure_token" in lowered
    assert "do not extract flight details yourself" in lowered
    assert "currency" in lowered


def test_system_prompt_does_not_ask_for_continuation_calls() -> None:
    lowered = SYSTEM_PROMPT.lower()
    assert "make continuation requests" in lowered


def _model_request(
    messages: list[Any], response_format: Any = None
) -> ModelRequest[Any]:
    return ModelRequest(
        model=None, messages=messages, response_format=response_format, tool_choice=None
    )


def _tool(name: str, call_id: str) -> ToolMessage:
    return ToolMessage(content="[]", tool_call_id=call_id, name=name)


def _recording_handler() -> tuple[list[ModelRequest[Any]], Any]:
    seen: list[ModelRequest[Any]] = []

    def handler(request: ModelRequest[Any]) -> str:
        seen.append(request)
        return "result"

    return seen, handler


def test_first_invocation_forces_tool_call_and_disables_structured_output() -> None:
    seen, handler = _recording_handler()
    request = _model_request([HumanMessage(content="research")])

    assert (
        RequireResearchToolsMiddleware().wrap_model_call(request, handler) == "result"
    )
    assert seen[0].tool_choice == "any"
    assert seen[0].response_format is None


def test_geocode_and_airport_results_do_not_release() -> None:
    seen, handler = _recording_handler()
    request = _model_request(
        [
            HumanMessage(content="research"),
            _tool("travel-discovery_geocode", "g1"),
            _tool("travel-discovery_search_airports", "g2"),
        ]
    )

    RequireResearchToolsMiddleware().wrap_model_call(request, handler)

    assert seen[0].tool_choice == "any"
    assert seen[0].response_format is None


def test_flight_result_alone_does_not_release() -> None:
    seen, handler = _recording_handler()
    request = _model_request(
        [HumanMessage(content="research"), _tool(transport.FLIGHT_TOOL_NAME, "f1")]
    )

    RequireResearchToolsMiddleware().wrap_model_call(request, handler)

    assert seen[0].tool_choice == "any"


def test_hotel_result_alone_does_not_release() -> None:
    seen, handler = _recording_handler()
    request = _model_request(
        [HumanMessage(content="research"), _tool(transport.HOTEL_TOOL_NAME, "h1")]
    )

    RequireResearchToolsMiddleware().wrap_model_call(request, handler)

    assert seen[0].tool_choice == "any"


def test_both_results_restore_original_request() -> None:
    sentinel = object()
    seen, handler = _recording_handler()
    request = _model_request(
        [
            HumanMessage(content="research"),
            _tool(transport.FLIGHT_TOOL_NAME, "f1"),
            _tool(transport.HOTEL_TOOL_NAME, "h1"),
        ],
        response_format=sentinel,
    )

    RequireResearchToolsMiddleware().wrap_model_call(request, handler)

    assert seen[0] is request
    assert seen[0].response_format is sentinel
    assert seen[0].tool_choice is None


@pytest.mark.asyncio
async def test_async_middleware_forces_then_releases() -> None:
    seen: list[ModelRequest[Any]] = []

    async def handler(request: ModelRequest[Any]) -> str:
        seen.append(request)
        return "result"

    middleware = RequireResearchToolsMiddleware()
    initial = _model_request([HumanMessage(content="research")])
    assert await middleware.awrap_model_call(initial, handler) == "result"
    assert seen[-1].tool_choice == "any"
    assert seen[-1].response_format is None

    complete = _model_request(
        [
            HumanMessage(content="research"),
            _tool(transport.FLIGHT_TOOL_NAME, "f1"),
            _tool(transport.HOTEL_TOOL_NAME, "h1"),
        ]
    )
    await middleware.awrap_model_call(complete, handler)
    assert seen[-1] is complete
