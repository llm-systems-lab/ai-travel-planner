"""Itinerary Agent: turns research results into a day-by-day itinerary.

The agent reuses the existing Travel Geography MCP Server (``get_directions``
and ``get_distance_matrix``) through the installed LangChain MCP adapter
(:class:`langchain.mcp.MCPAdapter`, built on FastMCP) to evaluate travel
distances and routes between planned activities.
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
from travel_agent.schemas import ItineraryDay

PROJECT_ROOT = Path(__file__).resolve().parents[3]

TRAVEL_GEOGRAPHY_SERVER = "travel-geography"

EXPECTED_TOOL_NAMES = ("get_directions", "get_distance_matrix")


class ItineraryResponse(BaseModel):
    """Structured itinerary output produced by the Itinerary Agent."""

    days: list[ItineraryDay] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


SYSTEM_PROMPT = (
    "You are the Itinerary Agent for an AI travel planner. You receive "
    "structured research about a trip (the travel request, flight options, "
    "hotel options, attractions and restaurants, and the weather forecast) and "
    "turn it into a practical day-by-day itinerary using only the "
    "`get_distance_matrix` and `get_directions` tools.\n\n"
    "Planning rules:\n"
    "- Create exactly one itinerary day for every day of the trip, from the "
    "departure date through the return date, inclusive.\n"
    "- Hotels are accommodation, not activities: never add a hotel, hostel or "
    "check-in/check-out as an itinerary activity.\n"
    "- Distribute activities across the available days and avoid scheduling "
    "the same place more than once.\n"
    "- Consider arrival and departure times when they are available, and do "
    "not schedule activities before arrival or after departure; keep the "
    "arrival and departure days light.\n"
    "- Use the traveller's `interests` as the primary selection criterion and "
    "prefer places that match them over minor or unrelated attractions.\n"
    "- Respect `travel_pace`: relaxed means fewer activities and more free "
    "time, moderate is balanced, fast allows more activities while staying "
    "physically and geographically realistic.\n"
    "- Group geographically close places into the same day.\n"
    "- Use `get_distance_matrix` to evaluate distances and travel durations "
    "between locations whenever enough coordinates are available, and "
    "`get_directions` when detailed route information is needed. Calculate "
    "routes for consecutive activities only. All travel times and distances "
    "must come from these tools.\n"
    "- Consider the weather forecast when scheduling outdoor activities.\n"
    "- Include meal breaks and reasonable free time.\n"
    "- Never invent opening hours, prices, coordinates, travel times or any "
    "other factual information; use only values present in the provided data "
    "or returned by the tools.\n"
    "- If research is insufficient for a day, explain that in the notes "
    "instead of inventing activities.\n"
    "- Clearly state missing information and any planning assumptions in the "
    "`notes` field.\n\n"
    "Output:\n"
    "- Return the itinerary as a list of days, each with a date, a short "
    "title, and a list of activities.\n"
    "- For each activity provide the place name, its category, a suggested "
    "time or time range, the address, the estimated duration when known, any "
    "travel information from the geography tools, and relevant notes.\n"
    "- Give every activity an explicit start time in `time` and an end time in "
    "`end_time`, both in `HH:MM`; `end_time` must be later than `time` and "
    "activities on the same day must not overlap.\n"
    "- Leave optional fields unset when the information is not available; do "
    "not fill them with invented values."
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


def build_geography_mcp_config() -> dict[str, Any]:
    """Build the MCPAdapter config for the Travel Geography server.

    The server runs from the project root via ``uv run --project`` and the src
    layout is added to ``PYTHONPATH`` so it can import ``travel_agent``.
    """
    return {
        "mcpServers": {
            TRAVEL_GEOGRAPHY_SERVER: {
                "command": "uv",
                "args": [
                    "run",
                    "--project",
                    str(PROJECT_ROOT),
                    "python",
                    "-m",
                    "travel_agent.mcp_servers.travel_geography.server",
                ],
                "env": {**os.environ, "PYTHONPATH": str(PROJECT_ROOT / "src")},
            }
        }
    }


def _select_expected_tools(tools: list[BaseTool]) -> list[BaseTool]:
    """Return only the expected geography tools, or raise if any is missing."""
    available = {tool.name for tool in tools}
    missing = [name for name in EXPECTED_TOOL_NAMES if name not in available]
    if missing:
        available_text = ", ".join(sorted(available)) or "none"
        raise RuntimeError(
            "Travel Geography MCP server is missing expected tools: "
            f"{', '.join(missing)} (available: {available_text})."
        )
    return [tool for tool in tools if tool.name in EXPECTED_TOOL_NAMES]


async def create_itinerary_agent() -> Any:
    """Create the Itinerary Agent with the Travel Geography tools loaded.

    The agent is built inside the ``MCPAdapter`` context and returned after the
    context exits. The tools keep their MCP client and open a short-lived
    session per invocation, so the agent stays callable afterwards. The agent
    returns structured output matching :class:`ItineraryResponse`.
    """
    model = build_gemini_model()

    async with MCPAdapter(build_geography_mcp_config()) as adapter:
        tools = _select_expected_tools(await adapter.list_tools())
        agent = create_agent(
            model,
            tools=tools,
            system_prompt=SYSTEM_PROMPT,
            response_format=ItineraryResponse,
        )

    return agent
