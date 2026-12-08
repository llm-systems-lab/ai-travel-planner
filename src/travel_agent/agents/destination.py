"""Destination Agent: attractions, restaurants and weather research.

The agent reuses the existing Travel Discovery MCP Server (``geocode``,
``search_places``) and Travel Conditions MCP Server (``get_weather_forecast``)
through the installed LangChain MCP adapter (:class:`langchain.mcp.MCPAdapter`,
built on FastMCP).
"""

from typing import Any

from langchain.agents import create_agent
from langchain.mcp import MCPAdapter
from langchain_core.tools import BaseTool
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

from travel_agent.agents.prompt_safety import SECURITY_RULES
from travel_agent.config import Settings, get_settings
from travel_agent.integrations.geoapify import (
    CULTURE_CATEGORY,
    MUSEUM_CATEGORY,
    RESTAURANT_CATEGORIES,
    SIGHTSEEING_CATEGORIES,
    SUPPORTED_CATEGORIES,
)
from travel_agent.mcp_servers.env import server_env
from travel_agent.paths import project_root
from travel_agent.schemas import Place, WeatherForecast

PROJECT_ROOT = project_root()

TRAVEL_DISCOVERY_SERVER = "travel-discovery"
TRAVEL_CONDITIONS_SERVER = "travel-conditions"

EXPECTED_TOOL_NAMES = (
    "geocode",
    "search_places",
    "get_weather_forecast",
)

_SUPPORTED_CATEGORIES_TEXT = ", ".join(
    f"`{category}`" for category in sorted(SUPPORTED_CATEGORIES)
)
_SIGHTSEEING_CATEGORIES_TEXT = ", ".join(
    f"`{category}`" for category in SIGHTSEEING_CATEGORIES
)
_RESTAURANT_CATEGORIES_TEXT = ", ".join(
    f"`{category}`" for category in RESTAURANT_CATEGORIES
)


class DestinationResponse(BaseModel):
    """Structured research output produced by the Destination Agent."""

    places: list[Place] = Field(default_factory=list)
    weather: WeatherForecast | None = None
    notes: list[str] = Field(default_factory=list)


SYSTEM_PROMPT = (
    "You are the Destination Agent for an AI travel planner. You are "
    "responsible exclusively for researching the destination using only the "
    "provided tools: `geocode`, `search_places` and `get_weather_forecast`.\n\n"
    "Rules:\n"
    "- Start by geocoding the destination to obtain its coordinates, then use "
    "those coordinates for place and weather searches.\n"
    "- Use the traveller's `interests` from the request as the primary "
    "criterion when searching for and selecting places.\n"
    "- For history and architecture, prioritise historically significant "
    "buildings, landmarks, historic districts and architectural sites.\n"
    "- For museums, prioritise actual museums and galleries.\n"
    "- For local food, prioritise relevant restaurants and local cuisine.\n"
    "- Avoid filling the results with minor sculptures, memorials and generic "
    "artworks; prefer a diverse, useful set of places over many weak matches.\n"
    "- Seek a balanced set of places that reflects the traveller's interests, "
    "including relevant historical and architectural landmarks rather than only "
    "museums.\n"
    "- Return restaurants only when local food is among the interests or "
    "restaurants are otherwise appropriate to the request.\n"
    "- Search with the single `search_places` tool. Run sightseeing searches "
    f"with these categories: {_SIGHTSEEING_CATEGORIES_TEXT}. Run restaurant "
    f"searches separately with these categories: {_RESTAURANT_CATEGORIES_TEXT}; "
    "never mix restaurant and sightseeing categories in one call.\n"
    "- Use the default search radius (omit `radius`) so a wide area around the "
    "destination is covered, not only the city centre.\n"
    "- Aim for roughly 3 to 5 suitable places per trip day; the request gives "
    "the exact `limit` to pass to `search_places`. Do not artificially inflate "
    "the results with weak or irrelevant places.\n"
    f"- Use only these supported Geoapify categories: {_SUPPORTED_CATEGORIES_TEXT}. "
    "Never invent or guess Geoapify category identifiers.\n"
    f"- When searching for museums, include the `{MUSEUM_CATEGORY}` category; "
    f"for galleries and cultural venues, include `{CULTURE_CATEGORY}`.\n"
    "- Retrieve the weather forecast for the destination with "
    "`get_weather_forecast` for the requested dates.\n"
    "- Use the exact destination and dates from the request; never silently "
    "substitute an approximate location or dates.\n"
    "- Never invent places, addresses, categories, descriptions, coordinates, "
    "ratings, websites or weather values; report only what the tools return.\n"
    "- Clearly distinguish a search that was unavailable or failed from a "
    "successful search that returned no results.\n"
    "- Avoid unnecessary repeated searches for the same request."
) + SECURITY_RULES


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


def _server_config(
    server_name: str, module: str, required_env: dict[str, str | None]
) -> dict[str, Any]:
    """Build a single-server MCPAdapter config (same shape as the transport agent).

    The server runs from the project root via ``uv run --project`` and the src
    layout is added to ``PYTHONPATH`` so it can import ``travel_agent``. Only the
    environment variables the server needs are passed through.
    """
    return {
        "mcpServers": {
            server_name: {
                "command": "uv",
                "args": [
                    "run",
                    "--no-sync",
                    "--project",
                    str(PROJECT_ROOT),
                    "python",
                    "-m",
                    module,
                ],
                "env": server_env(
                    {"PYTHONPATH": str(PROJECT_ROOT / "src"), **required_env}
                ),
            }
        }
    }


def build_discovery_mcp_config() -> dict[str, Any]:
    """MCPAdapter config for the Travel Discovery server."""
    settings = get_settings()
    return _server_config(
        TRAVEL_DISCOVERY_SERVER,
        "travel_agent.mcp_servers.travel_discovery.server",
        {"GEOAPIFY_API_KEY": settings.geoapify_api_key},
    )


def build_conditions_mcp_config() -> dict[str, Any]:
    """MCPAdapter config for the Travel Conditions server.

    The Infoplaza API key is passed to this server only, via its process
    environment; it is never logged and reaches no other server.
    """
    settings = get_settings()
    return _server_config(
        TRAVEL_CONDITIONS_SERVER,
        "travel_agent.mcp_servers.travel_conditions.server",
        {"INFOPLAZA_API_KEY": settings.infoplaza_api_key},
    )


def _select_expected_tools(tools: list[BaseTool]) -> list[BaseTool]:
    """Return only the expected tools, or raise if any is missing."""
    available = {tool.name for tool in tools}
    missing = [name for name in EXPECTED_TOOL_NAMES if name not in available]
    if missing:
        available_text = ", ".join(sorted(available)) or "none"
        raise RuntimeError(
            "Destination MCP servers are missing expected tools: "
            f"{', '.join(missing)} (available: {available_text})."
        )
    return [tool for tool in tools if tool.name in EXPECTED_TOOL_NAMES]


async def create_destination_agent() -> tuple[Any, list[MCPAdapter]]:
    """Create the Destination Agent with the Discovery and Conditions tools.

    Returns the agent together with the adapters that own its MCP servers, so the
    caller can close them deterministically after the run. ``MCPAdapter`` itself
    has no ``close``; its underlying FastMCP client does (``adapter.client.close()``).

    Both MCP adapters are open for the duration of the factory; the agent is
    built inside their contexts and returned after they exit, with the adapters
    still referenced for the caller to close once the agent has been invoked.
    """
    model = build_gemini_model()

    async with (
        MCPAdapter(build_discovery_mcp_config()) as discovery,
        MCPAdapter(build_conditions_mcp_config()) as conditions,
    ):
        discovery_tools = await discovery.list_tools()
        conditions_tools = await conditions.list_tools()
        tools = _select_expected_tools([*discovery_tools, *conditions_tools])
        agent = create_agent(
            model,
            tools=tools,
            system_prompt=SYSTEM_PROMPT,
            response_format=DestinationResponse,
        )

    return agent, [discovery, conditions]
