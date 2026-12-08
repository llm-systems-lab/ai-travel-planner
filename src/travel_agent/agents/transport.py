"""Transport Agent: flight and hotel research via MCP servers.

The agent reuses the existing Travel Search MCP Server (``search_flights`` and
``search_hotels``) and the Travel Discovery MCP Server (``geocode`` and
``search_airports``) through the installed LangChain MCP adapter
(:class:`langchain.mcp.MCPAdapter`, built on FastMCP).
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ModelRequest
from langchain.mcp import MCPAdapter
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

from travel_agent.agents.prompt_safety import SECURITY_RULES
from travel_agent.config import Settings, get_settings
from travel_agent.mcp_servers.env import server_env
from travel_agent.paths import project_root
from travel_agent.schemas import FlightOption, HotelOption

logger = logging.getLogger(__name__)

PROJECT_ROOT = project_root()

FLIGHT_TOOL_NAME = "travel-search_search_flights"
HOTEL_TOOL_NAME = "travel-search_search_hotels"

# Both search tools must actually run before the agent may return a structured
# response; geocoding and airport discovery alone are not sufficient.
_RESEARCH_TOOL_NAMES = (FLIGHT_TOOL_NAME, HOTEL_TOOL_NAME)

# The adapter exposes a multi-server MCPConfig as one FastMCP client group, so
# tool names are prefixed with the server name (``<server>_<tool>``).
EXPECTED_TOOL_NAMES = (
    "travel-discovery_geocode",
    "travel-discovery_search_airports",
    "travel-search_search_flights",
    "travel-search_search_hotels",
)


class TransportResponse(BaseModel):
    """Structured research output produced by the Transport Agent."""

    flight_options: list[FlightOption] = Field(default_factory=list)
    hotel_options: list[HotelOption] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


SYSTEM_PROMPT = (
    "You are the Transport Agent for an AI travel planner. You research "
    "flights and hotels only, in this order, using the available tools.\n\n"
    "Workflow:\n"
    "1. Geocode the origin city with `travel-discovery_geocode` to get its "
    "coordinates.\n"
    "2. Geocode the destination city with `travel-discovery_geocode` to get its "
    "coordinates.\n"
    "3. Search international airports near the origin with "
    "`travel-discovery_search_airports`, passing the origin city name as "
    "`city`.\n"
    "4. Search international airports near the destination with "
    "`travel-discovery_search_airports`, passing the destination city name as "
    "`city`.\n"
    "5. Use the `iata_codes` returned by each `travel-discovery_search_airports` "
    "call. Use every airport that has a valid IATA code and never invent or "
    "hardcode airport codes. Join the origin codes with commas for "
    "`departure_id`, and the destination codes with commas for `arrival_id`.\n"
    "6. Search flights with `travel-search_search_flights` using those "
    "comma-separated codes, the exact trip dates and the trip's `currency`. The "
    "tool retrieves round-trip return flights automatically and the application "
    "parses the results, so do not make continuation requests, do not handle "
    "`departure_token`, and do not extract flight details yourself. Do not "
    "repeat an identical search after a valid no-results response.\n"
    "7. Search hotels with `travel-search_search_hotels` using the exact "
    "destination and stay dates and the trip's `currency`.\n"
    "8. Return flights, hotels and notes in the structured response.\n\n"
    "Rules:\n"
    "- You must actually call the research tools before returning the structured "
    "response: `travel-discovery_geocode`, `travel-discovery_search_airports`, "
    "`travel-search_search_flights` and `travel-search_search_hotels`. Never "
    "return flight or hotel options that did not come from a tool call.\n"
    "- Respect the passenger count and children's ages when the tool supports "
    "them, and the requested currency and hotel preferences where supported.\n"
    "- If airport discovery fails for one or both cities, record a clear note, "
    "do not invent or substitute airport codes, and continue with the hotel "
    "search; if no airport codes are available, skip the flight search and say "
    "so in the notes.\n"
    "- If a flight search returns no offers, record that and continue with the "
    "hotel search; never repeat the same flight search.\n"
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


def _server_config(module: str, required_env: dict[str, str | None]) -> dict[str, Any]:
    """Build a stdio MCP server config for a ``travel_agent`` server module.

    Servers run from the project root via ``uv run --project`` and the src
    layout is added to ``PYTHONPATH`` so they can import ``travel_agent``. Only
    the environment variables the server needs are passed through.
    """
    return {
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
        "env": server_env({"PYTHONPATH": str(PROJECT_ROOT / "src"), **required_env}),
    }


def build_mcp_config() -> dict[str, Any]:
    """MCPAdapter configuration for the Travel Search and Travel Discovery servers."""
    settings = get_settings()
    return {
        "mcpServers": {
            "travel-search": _server_config(
                "travel_agent.mcp_servers.travel_search.server",
                {"SERPAPI_API_KEY": settings.serpapi_api_key},
            ),
            "travel-discovery": _server_config(
                "travel_agent.mcp_servers.travel_discovery.server",
                {"GEOAPIFY_API_KEY": settings.geoapify_api_key},
            ),
        }
    }


def _select_expected_tools(tools: list[BaseTool]) -> list[BaseTool]:
    """Return only the expected tools, or raise if any is missing."""
    available = {tool.name for tool in tools}
    missing = [name for name in EXPECTED_TOOL_NAMES if name not in available]
    if missing:
        available_text = ", ".join(sorted(available)) or "none"
        raise RuntimeError(
            "Transport MCP servers are missing expected tools: "
            f"{', '.join(missing)} (available: {available_text})."
        )
    return [tool for tool in tools if tool.name in EXPECTED_TOOL_NAMES]


def _with_flight_logging(tool: BaseTool) -> BaseTool:
    """Temporarily log the exact arguments the agent passes to the flight tool.

    Wraps the tool coroutine so the values are logged as actually invoked, not
    as inferred from the prompt. Only the flight tool is wrapped.
    """
    if tool.name != FLIGHT_TOOL_NAME:
        return tool
    coroutine = getattr(tool, "coroutine", None)
    if coroutine is None:
        return tool

    async def logged(*args: Any, **kwargs: Any) -> Any:
        return_date = kwargs.get("return_date")
        logger.info(
            "search_flights invoked: departure_id=%s arrival_id=%s "
            "outbound_date=%s return_date=%s trip_type=%s",
            kwargs.get("departure_id"),
            kwargs.get("arrival_id"),
            kwargs.get("outbound_date"),
            return_date,
            "round_trip" if return_date else "one_way",
        )
        return await coroutine(*args, **kwargs)

    return tool.model_copy(update={"coroutine": logged})


def _with_forced_currency(tool: BaseTool, currency: str | None) -> BaseTool:
    """Force the authoritative request currency onto flight/hotel search calls.

    The currency comes from Python (``request.currency``), never from the LLM: any
    ``currency`` argument the model supplies is overwritten so the MCP tool always
    receives the requested currency.
    """
    if currency is None or tool.name not in (FLIGHT_TOOL_NAME, HOTEL_TOOL_NAME):
        return tool
    coroutine = getattr(tool, "coroutine", None)
    if coroutine is None:
        return tool

    async def forced(*args: Any, **kwargs: Any) -> Any:
        kwargs["currency"] = currency
        return await coroutine(*args, **kwargs)

    return tool.model_copy(update={"coroutine": forced})


def _research_tools_completed(request: ModelRequest[Any]) -> bool:
    """Return True once both required search tools have produced a ToolMessage."""
    called = {
        getattr(message, "name", None)
        for message in request.messages
        if isinstance(message, ToolMessage)
    }
    return all(name in called for name in _RESEARCH_TOOL_NAMES)


class RequireResearchToolsMiddleware(AgentMiddleware):
    """Force tool calling until both research search tools have been used.

    While either ``travel-search_search_flights`` or
    ``travel-search_search_hotels`` has not produced a ``ToolMessage``, the model
    request is sent with structured output disabled and ``tool_choice="any"`` so
    the model must call a tool instead of returning a structured response. Once
    both have run, the request is passed through unchanged, restoring the
    provider structured-output strategy (``TransportResponse``).
    """

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Any],
    ) -> Any:
        if _research_tools_completed(request):
            return handler(request)
        return handler(request.override(response_format=None, tool_choice="any"))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[Any]],
    ) -> Any:
        if _research_tools_completed(request):
            return await handler(request)
        return await handler(request.override(response_format=None, tool_choice="any"))


async def create_transport_agent(
    currency: str | None = None,
) -> tuple[Any, list[MCPAdapter]]:
    """Create the Transport Agent with the Travel Search MCP tools loaded.

    Returns the agent together with the adapters that own its MCP servers, so the
    caller can close them deterministically after the run. ``MCPAdapter`` itself
    has no ``close``; its underlying FastMCP client does (``adapter.client.close()``).

    ``currency`` is the trip's requested currency (``request.currency``); it is
    forced onto every flight and hotel search call so the model cannot change or
    omit it. The agent is built inside the ``MCPAdapter`` context and returned
    after the context exits; the adapter stays referenced so the caller can close
    it once the agent has been invoked.
    """
    model = build_gemini_model()

    async with MCPAdapter(build_mcp_config()) as adapter:
        tools = [
            _with_forced_currency(_with_flight_logging(tool), currency)
            for tool in _select_expected_tools(await adapter.list_tools())
        ]
        agent = create_agent(
            model,
            tools=tools,
            system_prompt=SYSTEM_PROMPT,
            middleware=[RequireResearchToolsMiddleware()],
            response_format=TransportResponse,
        )

    return agent, [adapter]
