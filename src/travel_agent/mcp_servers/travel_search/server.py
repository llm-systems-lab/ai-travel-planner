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
from travel_agent.schemas import normalize_currency_code, supported_currency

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


def _flight_options(response: Any) -> list[dict[str, Any]]:
    """Return every flight option from a SerpApi response (best then other)."""
    if not isinstance(response, dict):
        return []
    options: list[dict[str, Any]] = []
    for key in ("best_flights", "other_flights"):
        value = response.get(key)
        if isinstance(value, list):
            options.extend(option for option in value if isinstance(option, dict))
    return options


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


_FLIGHT_LEG_FIELDS = ("airline", "flight_number", "duration")
_AIRPORT_FIELDS = ("id", "time")
_FLIGHT_OPTION_FIELDS = ("total_duration", "price", "departure_token")


def _prune_airport(value: Any) -> dict[str, Any]:
    """Keep only the ``id`` and ``time`` of an airport object."""
    if not isinstance(value, dict):
        return {}
    return {key: value[key] for key in _AIRPORT_FIELDS if key in value}


def _prune_flight_leg(leg: Any) -> dict[str, Any]:
    """Keep only the leg fields parsed by ``flights.py``."""
    if not isinstance(leg, dict):
        return {}
    pruned: dict[str, Any] = {}
    if "departure_airport" in leg:
        pruned["departure_airport"] = _prune_airport(leg["departure_airport"])
    if "arrival_airport" in leg:
        pruned["arrival_airport"] = _prune_airport(leg["arrival_airport"])
    for key in _FLIGHT_LEG_FIELDS:
        if key in leg:
            pruned[key] = leg[key]
    return pruned


def _prune_flight_option(option: Any) -> dict[str, Any]:
    """Keep only the option fields parsed by ``flights.py``."""
    if not isinstance(option, dict):
        return {}
    pruned: dict[str, Any] = {}
    flights = option.get("flights")
    if isinstance(flights, list):
        pruned["flights"] = [_prune_flight_leg(leg) for leg in flights]
    for key in _FLIGHT_OPTION_FIELDS:
        if key in option:
            pruned[key] = option[key]
    return pruned


def _prune_flight_response(response: dict[str, Any]) -> dict[str, Any]:
    """Keep only the flight options and fields consumed downstream."""
    pruned: dict[str, Any] = {}
    for key in ("best_flights", "other_flights"):
        options = response.get(key)
        if isinstance(options, list):
            pruned[key] = [_prune_flight_option(option) for option in options]
    return pruned


def _echoed_currency(response: Any) -> str | None:
    """Return the currency the provider echoes for a search, if any.

    SerpApi echoes the executed parameters in ``search_parameters``; that echo is
    the provider's own evidence of the currency the prices are actually in.
    """
    if not isinstance(response, dict):
        return None
    params = response.get("search_parameters")
    if not isinstance(params, dict):
        return None
    return normalize_currency_code(params.get("currency"))


def _confirmed_currency(requested: str | None, *responses: Any) -> str | None:
    """Return the requested currency only when the provider confirms it.

    Shared by flight and hotel parsing so the trust rule cannot drift. SerpApi
    echoes the executed parameters in ``search_parameters``; the requested
    currency is trusted only when every relevant response echoes the same
    supported currency, so a currency that was merely sent (but not applied) is
    never assumed. A missing/mismatched echo, or an unsupported requested code,
    yields ``None`` (unknown).
    """
    requested_code = supported_currency(requested)
    if requested_code is None or not responses:
        return None
    for response in responses:
        if _echoed_currency(response) != requested_code:
            return None
    return requested_code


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
    returned with an added ``return_options`` (every return option fetched for
    that outbound, when available; the first is also ``return_option``),
    ``return_status`` and ``requested_currency``. One-way searches return the raw
    response with ``return_status="one_way"``. An explicit ``departure_token``
    argument performs only that continuation request and returns its raw response.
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
        # Explicit continuation request: return its pruned response.
        if isinstance(outbound, dict):
            pruned = _prune_flight_response(outbound)
            pruned["requested_currency"] = currency
            pruned["confirmed_currency"] = _confirmed_currency(currency, outbound)
            return pruned
        return outbound

    if not isinstance(outbound, dict):
        return {
            "status": "malformed",
            "flights": [],
            "message": "Flight search returned an unexpected response.",
        }

    pruned = _prune_flight_response(outbound)
    pruned["requested_currency"] = currency
    pruned["confirmed_currency"] = _confirmed_currency(currency, outbound)
    if return_date is None:
        pruned["return_status"] = "one_way"
        return pruned

    token = _first_departure_token(outbound)
    if token is None:
        pruned["return_status"] = "missing_token"
        return pruned

    continuation_params = dict(params)
    continuation_params["departure_token"] = token
    try:
        continuation = await client.search_flights(**continuation_params)
    except SerpApiError as exc:
        if NO_RESULTS_MARKER in str(exc).lower():
            pruned["return_status"] = "empty"
        else:
            pruned["return_status"] = "failed"
        return pruned

    return_options = [
        _prune_flight_option(option) for option in _flight_options(continuation)
    ]
    if not return_options:
        pruned["return_status"] = "empty"
    else:
        # Every return option fetched for this outbound is returned so the parser
        # can offer multiple complete round trips at no extra provider cost. The
        # first is also exposed as ``return_option`` for backward compatibility.
        pruned["return_options"] = return_options
        pruned["return_option"] = return_options[0]
        pruned["return_status"] = "available"
        # A complete round trip is labelled only when both directions confirm.
        pruned["confirmed_currency"] = _confirmed_currency(
            currency, outbound, continuation
        )
    return pruned


@server.tool()
async def search_hotels(
    ctx: Context[SerpApiClient],
    q: str,
    check_in_date: str,
    check_out_date: str,
    currency: str | None = None,
) -> dict[str, Any]:
    """Search Google Hotels for a query and stay dates.

    ``q`` is a free-text search (for example ``"hotels in Paris"``) and dates
    use ``YYYY-MM-DD``. ``currency`` is the requested three-letter currency code;
    when set it is forwarded to SerpApi so prices come back in that currency, and
    the parsed ``hotels`` list always records the currency the provider actually
    used (never assumed). Returns only a deterministic ``hotels`` list parsed
    from the response (prices, currency, rating, review count, hotel class,
    coordinates and URLs).
    """
    client = _client(ctx)
    params: dict[str, Any] = {
        "q": q,
        "check_in_date": check_in_date,
        "check_out_date": check_out_date,
    }
    if currency is not None:
        params["currency"] = currency
    try:
        data = await client.search_hotels(**params)
    except SerpApiError as exc:
        raise RuntimeError(f"Hotel search failed: {exc}") from exc

    return _with_normalized_hotels(data, check_in_date, check_out_date, currency)


def _malformed_hotels() -> dict[str, Any]:
    """Signal a malformed hotel response (no ``hotels`` key)."""
    return {
        "status": "malformed",
        "message": "Hotel search returned an unexpected response.",
    }


def _with_normalized_hotels(
    data: dict[str, Any],
    check_in_date: str,
    check_out_date: str,
    currency: str | None = None,
) -> dict[str, Any]:
    """Return only the deterministic ``hotels`` list parsed from the response.

    The raw SerpApi payload (properties, search metadata, brands, ads) is dropped:
    downstream code reads only the normalized ``hotels`` list. A response that
    cannot be normalized (missing/non-list ``properties`` or unparsable dates)
    returns a malformed payload without a ``hotels`` key, so downstream
    classification distinguishes it from a valid empty result.

    ``currency`` is the requested currency; it is used as the price currency only
    when the response confirms it was applied, so prices are never relabelled on
    the strength of the request alone.
    """
    if not isinstance(data, dict):
        return _malformed_hotels()

    properties = data.get("properties")
    if not isinstance(properties, list):
        return _malformed_hotels()

    try:
        check_in = date.fromisoformat(check_in_date)
        check_out = date.fromisoformat(check_out_date)
    except ValueError:
        return _malformed_hotels()

    default_currency = _confirmed_currency(currency, data)
    hotels = []
    for prop in properties:
        if not isinstance(prop, dict):
            continue
        hotel = hotel_from_property(
            prop,
            check_in_date=check_in,
            check_out_date=check_out,
            default_currency=default_currency,
        )
        if hotel is not None:
            hotels.append(hotel.model_dump(mode="json"))

    return {"hotels": hotels}


def main() -> None:
    """Run the server using stdio transport."""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
