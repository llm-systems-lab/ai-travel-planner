"""Shared LangChain chat-model factory for the Travel Planner agents.

Every agent talks to the same OpenRouter-backed :class:`ChatOpenAI` model. The
factory is the single place that constructs the model, so the provider, model
name and base URL are configured once.

Structured outputs use an explicit LangChain :class:`ToolStrategy` so they are
produced through tool/function calling. That is the strategy OpenRouter's
OpenAI-compatible providers support reliably, unlike provider-native
``json_schema`` response formats, which many models do not implement.

There is no fallback provider: a missing ``OPEN_ROUTER_API_KEY`` raises
immediately.
"""

from langchain.agents.structured_output import ToolStrategy
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from travel_agent.config import Settings, get_settings


def build_chat_model(settings: Settings | None = None) -> ChatOpenAI:
    """Create the configured OpenRouter chat model.

    Construction performs no network request; the model is only contacted when
    the agent is invoked. A missing ``OPEN_ROUTER_API_KEY`` raises a
    :class:`ValueError` rather than falling back to another provider.
    """
    resolved = settings or get_settings()
    api_key = resolved.open_router_api_key
    if not api_key:
        raise ValueError(
            "OPEN_ROUTER_API_KEY is not configured. Set it in the environment "
            "or `.env`."
        )
    return ChatOpenAI(
        model=resolved.open_router_model,
        base_url=resolved.open_router_base_url,
        api_key=api_key,
    )


def tool_strategy(schema: type[BaseModel]) -> ToolStrategy:
    """Return an explicit tool-calling structured-output strategy for ``schema``."""
    return ToolStrategy(schema=schema)
