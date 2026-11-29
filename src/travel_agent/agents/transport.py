"""Transport Agent: flight and hotel research via the Travel Search MCP server.

The agent reuses the existing Travel Search MCP Server (``search_flights`` and
``search_hotels``) through the installed LangChain MCP adapter
(:class:`langchain.mcp.MCPAdapter`, built on FastMCP). ``langchain-mcp-adapters``
is not used because it requires ``mcp<2`` and this project is on ``mcp 2.x``.
"""

import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastmcp.client.transports import StdioTransport
from langchain.agents import create_agent
from langchain.mcp import MCPAdapter
from langchain_core.tools import BaseTool
from langchain_google_genai import ChatGoogleGenerativeAI

from travel_agent.config import Settings, get_settings

PROJECT_ROOT = Path(__file__).resolve().parents[3]

TRAVEL_SEARCH_TOOL_NAMES = ("search_flights", "search_hotels")

SYSTEM_PROMPT = (
    "You are the Transport Agent for an AI travel planner. Your job is to "
    "research flights and hotels for the traveller's request using only the "
    "provided tools: `search_flights` and `search_hotels`.\n\n"
    "Rules:\n"
    "- Always call the tools to obtain real search results before answering.\n"
    "- Never invent prices, airlines, flight numbers, times, hotel names, "
    "addresses, ratings, amenities or booking URLs. Report only what the tools "
    "return.\n"
    "- If a search returns no usable results or fails, say so clearly instead "
    "of guessing.\n"
    "- You never make, hold or confirm a booking; you only present options.\n"
    "- Summarise the most relevant options grounded in the tool output (for "
    "flights: airline, times, stops, duration and price; for hotels: name, "
    "price and rating)."
)


def build_gemini_model(settings: Settings | None = None) -> ChatGoogleGenerativeAI:
    """Create the configured Gemini chat model.

    Construction performs no network request; the model is only contacted when
    the agent is invoked.
    """
    resolved = settings or get_settings()
    if not resolved.google_api_key:
        raise ValueError(
            "GOOGLE_API_KEY is not configured. Set it in the environment or `.env`."
        )
    return ChatGoogleGenerativeAI(
        model=resolved.gemini_model,
        google_api_key=resolved.google_api_key,
    )


def build_travel_search_transport() -> StdioTransport:
    """Build the stdio transport that launches the Travel Search MCP server.

    The server runs from the project root so it can load ``.env``, and the src
    layout is added to ``PYTHONPATH`` so it can import ``travel_agent``.
    """
    return StdioTransport(
        command="uv",
        args=[
            "run",
            "python",
            "-m",
            "travel_agent.mcp_servers.travel_search.server",
        ],
        cwd=str(PROJECT_ROOT),
        env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT / "src")},
    )


async def load_transport_tools(adapter: MCPAdapter) -> list[BaseTool]:
    """Load only the Travel Search tools from the MCP adapter."""
    tools = await adapter.list_tools()
    return [tool for tool in tools if tool.name in TRAVEL_SEARCH_TOOL_NAMES]


@asynccontextmanager
async def create_transport_agent(
    settings: Settings | None = None,
) -> AsyncGenerator[Any]:
    """Create the Transport Agent with the Travel Search MCP tools loaded.

    The MCP connection stays open for the lifetime of the context so a single
    server subprocess is reused, and it is closed when the context exits.
    """
    resolved = settings or get_settings()
    model = build_gemini_model(resolved)
    transport = build_travel_search_transport()

    async with MCPAdapter(transport) as adapter:
        tools = await load_transport_tools(adapter)
        yield create_agent(model, tools=tools, system_prompt=SYSTEM_PROMPT)
