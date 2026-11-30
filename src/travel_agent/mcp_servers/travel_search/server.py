"""Travel Search MCP server exposing SerpApi flight and hotel search tools.

The server reuses the existing :class:`SerpApiClient` and shares a single
client for the whole server lifetime via a lifespan context manager.

Run with stdio transport::

    uv run python -m travel_agent.mcp_servers.travel_search.server
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import date
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from travel_agent.hotels import hotel_from_property
from travel_agent.integrations.serpapi import SerpApiClient, SerpApiError

# SerpApi reports an empty Google Flights result as an error; treat it as a
# normal "no results" outcome rather than a fatal failure.
NO_RESULTS_MARKER = "returned any results"


@asynccontextmanager
async def _lifespan(_server: MCPServer) -> AsyncGenerator[SerpApiClient]:
    """Provide a single shared ``SerpApiClient`` for the server's lifetime."""
    async with SerpApiClient() as client:
        yield client


server = MCPServer("travel-search", lifespan=_lifespan)


def _client(ctx: Context[SerpApiClient]) -> SerpApiClient:
    return ctx.request_context.lifespan_context


@server.tool()
async def search_flights(
    ctx: Context[SerpApiClient],
    departure_id: str,
    arrival_id: str,
    outbound_date: str,
    return_date: str | None = None,
    flight_type: int = 2,
) -> dict[str, Any]:
    """Search Google Flights for flights between two locations and dates.

    ``departure_id`` and ``arrival_id`` are IATA codes or Google location IDs,
    and dates use ``YYYY-MM-DD``. Returns the raw SerpApi response.
    """
    client = _client(ctx)
    try:
        return await client.search_flights(
            departure_id=departure_id,
            arrival_id=arrival_id,
            outbound_date=outbound_date,
            return_date=return_date,
            type=flight_type,
        )
    except SerpApiError as exc:
        if NO_RESULTS_MARKER in str(exc).lower():
            return {
                "status": "no_results",
                "flights": [],
                "message": (
                    "No flights were found for this search. "
                    "Do not repeat the same flight search. "
                    "Continue with hotel search."
                ),
            }
        raise RuntimeError(f"Flight search failed: {exc}") from exc


@server.tool()
async def search_hotels(
    ctx: Context[SerpApiClient],
    q: str,
    check_in_date: str,
    check_out_date: str,
) -> dict[str, Any]:
    """Search Google Hotels for a query and stay dates.

    ``q`` is a free-text search (for example ``"hotels in Paris"``) and dates
    use ``YYYY-MM-DD``. Returns the raw SerpApi response plus a deterministic
    ``hotels`` list parsed from it (prices, currency, rating, review count,
    hotel class, coordinates and URLs).
    """
    client = _client(ctx)
    try:
        data = await client.search_hotels(
            q=q,
            check_in_date=check_in_date,
            check_out_date=check_out_date,
        )
    except SerpApiError as exc:
        raise RuntimeError(f"Hotel search failed: {exc}") from exc

    return _with_normalized_hotels(data, check_in_date, check_out_date)


def _with_normalized_hotels(
    data: dict[str, Any], check_in_date: str, check_out_date: str
) -> dict[str, Any]:
    """Attach a deterministic ``hotels`` list parsed from the raw response."""
    properties = data.get("properties")
    if not isinstance(properties, list):
        return data

    try:
        check_in = date.fromisoformat(check_in_date)
        check_out = date.fromisoformat(check_out_date)
    except ValueError:
        return data

    hotels = []
    for prop in properties:
        if not isinstance(prop, dict):
            continue
        hotel = hotel_from_property(
            prop,
            check_in_date=check_in,
            check_out_date=check_out,
        )
        if hotel is not None:
            hotels.append(hotel.model_dump(mode="json"))

    return {**data, "hotels": hotels}


def main() -> None:
    """Run the server using stdio transport."""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
