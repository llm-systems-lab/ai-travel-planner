"""Tests for the shared OpenRouter chat-model factory (mocked; no API calls)."""

from typing import Any

import pytest
from langchain.agents.structured_output import ToolStrategy
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from travel_agent.agents import model as model_module
from travel_agent.agents.model import build_chat_model, tool_strategy
from travel_agent.config import Settings


def make_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "open_router_api_key": "test-key",
        "open_router_model": "deepseek/deepseek-v4.1-flash",
        "open_router_base_url": "https://openrouter.ai/api/v1",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


class _Sample(BaseModel):
    choice: str


def test_build_chat_model_uses_configured_settings() -> None:
    model = build_chat_model(make_settings())

    assert isinstance(model, ChatOpenAI)
    assert model.model_name == "deepseek/deepseek-v4.1-flash"
    assert model.openai_api_base == "https://openrouter.ai/api/v1"


def test_build_chat_model_honours_overrides() -> None:
    model = build_chat_model(
        make_settings(
            open_router_model="custom/model",
            open_router_base_url="https://example.test/v1",
        )
    )

    assert model.model_name == "custom/model"
    assert model.openai_api_base == "https://example.test/v1"


def test_build_chat_model_defaults_to_cached_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(model_module, "get_settings", lambda: make_settings())

    model = build_chat_model()

    assert isinstance(model, ChatOpenAI)
    assert model.model_name == "deepseek/deepseek-v4.1-flash"


def test_build_chat_model_requires_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPEN_ROUTER_API_KEY", raising=False)

    with pytest.raises(ValueError, match="OPEN_ROUTER_API_KEY"):
        build_chat_model(make_settings(open_router_api_key=None))


def test_build_chat_model_does_not_fall_back_to_other_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPEN_ROUTER_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret")
    monkeypatch.setenv("OPENAI_API_KEY", "openai-secret")

    with pytest.raises(ValueError, match="OPEN_ROUTER_API_KEY"):
        build_chat_model(make_settings(open_router_api_key=None))


def test_tool_strategy_wraps_schema() -> None:
    strategy = tool_strategy(_Sample)

    assert isinstance(strategy, ToolStrategy)
    assert strategy.schema is _Sample
