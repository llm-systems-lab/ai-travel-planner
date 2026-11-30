"""Transport Agent: flight and hotel research via the Travel Search MCP server.

The agent reuses the existing Travel Search MCP Server (``search_flights`` and
``search_hotels``) through the installed LangChain MCP adapter
(:class:`langchain.mcp.MCPAdapter`, built on FastMCP).
"""

import os
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from langchain.mcp import MCPAdapter
from langchain_core.tools import BaseTool
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

from travel_agent.config import Settings, get_settings
from travel_agent.schemas import FlightOption, HotelOption

PROJECT_ROOT = Path(__file__).resolve().parents[3]

EXPECTED_TOOL_NAMES = ("search_flights", "search_hotels")


class TransportResponse(BaseModel):
    """Structured research output produced by the Transport Agent."""

    flight_options: list[FlightOption] = Field(default_factory=list)
    hotel_options: list[HotelOption] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


SYSTEM_PROMPT = (
    "You are the Transport Agent for an AI travel planner. You are responsible "
    "exclusively for flights and hotels, using only the `search_flights` and "
    "`search_hotels` tools.\n\n"
    "Rules:\n"
    "- Search flights using the exact origin, destination and dates in the "
    "request; never silently substitute approximate dates.\n"
    "- Search hotels using the exact destination and stay dates.\n"
    "- Respect the passenger count and children's ages when the tool supports "
    "them, and the requested currency and hotel preferences where supported.\n"
    "- Never invent flight or hotel information, prices, ratings or booking "
    "URLs; report only what the tools return.\n"
    "- For each hotel, copy the property's `link` into `website_url` exactly as "
    "returned. If a booking provider URL is explicitly present in the source "
    "data, copy it into `booking_url`. Never construct URLs, and never use "
    "SerpApi API endpoints (for example `serpapi_property_details_link` or "
    "review endpoints) as hotel or booking links; leave the field unset when no "
    "URL is available.\n"
    "- Clearly distinguish a search that was unavailable or failed from a "
    "successful search that returned no offers.\n"
    "- Never claim that a booking has been made; you only present options.\n"
    "- Avoid unnecessary repeated searches for the same request."
)


def build_gemini_model(settings: Settings | None = None) -> ChatGoogleGenerativeAI:
    """Create the configured Gemini chat model.

    Construction performs no network request; the model is only contacted when
    the agent is invoked.
    """
    resolved = settings or get_settings()
    api_key = resolved.gemini_api_key or resolved.google_api_key
    if not api_key:
        raise ValueError(
            "GEMINI_API_KEY is not configured. Set it in the environment or `.env`."
        )
    return ChatGoogleGenerativeAI(
        model=resolved.gemini_model,
        google_api_key=api_key,
    )


def build_mcp_config() -> dict[str, Any]:
    """Reuse the working MCPAdapter configuration for the Travel Search server.

    The server runs from the project root via ``uv run --project`` and the src
    layout is added to ``PYTHONPATH`` so it can import ``travel_agent``.
    """
    return {
        "mcpServers": {
            "travel-search": {
                "command": "uv",
                "args": [
                    "run",
                    "--project",
                    str(PROJECT_ROOT),
                    "python",
                    "-m",
                    "travel_agent.mcp_servers.travel_search.server",
                ],
                "env": {**os.environ, "PYTHONPATH": str(PROJECT_ROOT / "src")},
            }
        }
    }


def _select_expected_tools(tools: list[BaseTool]) -> list[BaseTool]:
    """Return only the two expected tools, or raise if either is missing."""
    available = {tool.name for tool in tools}
    missing = [name for name in EXPECTED_TOOL_NAMES if name not in available]
    if missing:
        available_text = ", ".join(sorted(available)) or "none"
        raise RuntimeError(
            "Travel Search MCP server is missing expected tools: "
            f"{', '.join(missing)} (available: {available_text})."
        )
    return [tool for tool in tools if tool.name in EXPECTED_TOOL_NAMES]


async def create_transport_agent() -> Any:
    """Create the Transport Agent with the Travel Search MCP tools loaded.

    The agent is built inside the ``MCPAdapter`` context and returned after the
    context exits. The tools keep their MCP client and open a short-lived
    session per invocation, so the agent stays callable afterwards.
    """
    model = build_gemini_model()

    async with MCPAdapter(build_mcp_config()) as adapter:
        tools = _select_expected_tools(await adapter.list_tools())
        agent = create_agent(
            model,
            tools=tools,
            system_prompt=SYSTEM_PROMPT,
            response_format=TransportResponse,
        )

    return agent
