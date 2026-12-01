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


def _first_departure_token(response: dict[str, Any]) -> str | None:
    """Return the first usable ``departure_token`` from an outbound response."""
    for key in ("best_flights", "other_flights"):
        options = response.get(key)
        if not isinstance(options, list):
            continue
        for option in options:
            if not isinstance(option, dict):
                continue
            token = option.get("departure_token")
            if isinstance(token, str) and token:
                return token
    return None


def _first_flight_option(response: Any) -> dict[str, Any] | None:
    """Return the first flight option from a SerpApi response, if any."""
    if not isinstance(response, dict):
        return None
    for key in ("best_flights", "other_flights"):
        options = response.get(key)
        if isinstance(options, list) and options and isinstance(options[0], dict):
            return options[0]
    return None


def _no_results() -> dict[str, Any]:
    return {
        "status": "no_results",
        "flights": [],
        "message": (
            "No flights were found for this search. "
            "Do not repeat the same flight search. "
            "Continue with hotel search."
        ),
    }


@server.tool()
async def search_flights(
    ctx: Context[SerpApiClient],
    departure_id: str,
    arrival_id: str,
    outbound_date: str,
    return_date: str | None = None,
    flight_type: int = 2,
    departure_token: str | None = None,
    currency: str | None = None,
) -> dict[str, Any]:
    """Search Google Flights and, for round trips, retrieve return flights.

    ``departure_id`` and ``arrival_id`` are IATA codes or Google location IDs,
    and dates use ``YYYY-MM-DD``. For a round trip this performs the required
    second SerpApi request with the outbound option's ``departure_token`` so the
    caller receives both directions in one result: the raw outbound response is
    returned with an added ``return_option`` (the first return option, when
    available), ``return_status`` and ``requested_currency``. One-way searches
    return the raw response with ``return_status="one_way"``. An explicit
    ``departure_token`` argument performs only that continuation request and
    returns its raw response.
    """
    client = _client(ctx)
    params: dict[str, Any] = {
        "departure_id": departure_id,
        "arrival_id": arrival_id,
        "outbound_date": outbound_date,
        "return_date": return_date,
        "type": flight_type,
    }
    if currency is not None:
        params["currency"] = currency
    if departure_token is not None:
        params["departure_token"] = departure_token

    try:
        outbound = await client.search_flights(**params)
    except SerpApiError as exc:
        if NO_RESULTS_MARKER in str(exc).lower():
            return _no_results()
        raise RuntimeError(f"Flight search failed: {exc}") from exc

    if departure_token is not None:
        # Explicit continuation request: return its raw response unchanged.
        return outbound

    if not isinstance(outbound, dict):
        return {
            "status": "malformed",
            "flights": [],
            "message": "Flight search returned an unexpected response.",
        }

    outbound["requested_currency"] = currency
    if return_date is None:
        outbound["return_status"] = "one_way"
        return outbound

    token = _first_departure_token(outbound)
    if token is None:
        outbound["return_status"] = "missing_token"
        return outbound

    continuation_params = dict(params)
    continuation_params["departure_token"] = token
    try:
        continuation = await client.search_flights(**continuation_params)
    except SerpApiError as exc:
        if NO_RESULTS_MARKER in str(exc).lower():
            outbound["return_status"] = "empty"
        else:
            outbound["return_status"] = "failed"
        return outbound

    return_option = _first_flight_option(continuation)
    if return_option is None:
        outbound["return_status"] = "empty"
    else:
        outbound["return_option"] = return_option
        outbound["return_status"] = "available"
    return outbound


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
