"""Orchestration nodes for the Travel Planner graph.

``transport_agent`` and ``destination_agent`` run in parallel; ``itinerary_agent``
then turns their research into a day-by-day plan, ``finalize_plan`` assembles the
:class:`~travel_agent.schemas.TravelPlan`, and ``notify_user`` delivers it through
the Travel Notification MCP server.
"""

import json
import os
from decimal import Decimal
from pathlib import Path
from typing import Any

from mcp import StdioServerParameters

from travel_agent.agents.destination import (
    DestinationResponse,
    create_destination_agent,
)
from travel_agent.agents.itinerary import ItineraryResponse, create_itinerary_agent
from travel_agent.agents.transport import TransportResponse, create_transport_agent
from travel_agent.mcp_client import MCPClient
from travel_agent.schemas import TravelPlan, TravelRequest
from travel_agent.state import TravelState

PROJECT_ROOT = Path(__file__).resolve().parents[3]

NOTIFICATION_SERVER_MODULE = "travel_agent.mcp_servers.travel_notification.server"


def _transport_prompt(request: TravelRequest) -> str:
    return (
        "Research transport for this trip.\n\n"
        f"Travel request:\n{request.model_dump_json(indent=2)}\n\n"
        "Find flight options for the exact origin, destination and dates, and "
        "hotel options for the destination and stay dates. Use only the "
        "available tools and report only what they return."
    )


def _destination_prompt(request: TravelRequest) -> str:
    return (
        "Research the destination for this trip.\n\n"
        f"Travel request:\n{request.model_dump_json(indent=2)}\n\n"
        "Resolve the destination coordinates, then find attractions and "
        "restaurants and retrieve the weather forecast for the travel dates. "
        "Use only the available tools and report only what they return."
    )


def _itinerary_prompt(state: TravelState) -> str:
    request = state["request"]
    weather = state.get("weather")
    payload = {
        "request": request.model_dump(mode="json"),
        "flight_options": [
            option.model_dump(mode="json") for option in state.get("flight_options", [])
        ],
        "hotel_options": [
            option.model_dump(mode="json") for option in state.get("hotel_options", [])
        ],
        "places": [place.model_dump(mode="json") for place in state.get("places", [])],
        "weather": weather.model_dump(mode="json") if weather else None,
    }
    return (
        "Build a day-by-day itinerary from this research.\n\n"
        f"{json.dumps(payload, indent=2)}\n\n"
        "Use the geography tools to evaluate distances and travel times between "
        "the planned activities. Do not invent any values."
    )


def initialize(state: TravelState) -> dict[str, Any]:
    """Validate the request and mark the search phase as started."""
    if state.get("request") is None:
        return {
            "status": "failed",
            "errors": ["No TravelRequest was provided to the workflow."],
        }
    return {"status": "searching"}


async def transport_agent(state: TravelState) -> dict[str, Any]:
    """Run the Transport Agent and store flight and hotel options."""
    request = state.get("request")
    if request is None:
        return {}
    if state.get("flight_options") or state.get("hotel_options"):
        return {}

    try:
        agent = await create_transport_agent()
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": _transport_prompt(request)}]}
        )
    except Exception as exc:
        return {
            "errors": [f"Transport Agent failed: {exc}"],
            "notes": ["Flight and hotel research failed; no transport data available."],
        }

    response = result.get("structured_response")
    if not isinstance(response, TransportResponse):
        return {
            "errors": ["Transport Agent returned no structured result."],
            "notes": ["Flight and hotel research produced no usable data."],
        }

    return {
        "flight_options": response.flight_options,
        "hotel_options": response.hotel_options,
        "notes": response.notes,
    }


async def destination_agent(state: TravelState) -> dict[str, Any]:
    """Run the Destination Agent and store places and the weather forecast."""
    request = state.get("request")
    if request is None:
        return {}
    if state.get("places") or state.get("weather") is not None:
        return {}

    try:
        agent = await create_destination_agent()
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": _destination_prompt(request)}]}
        )
    except Exception as exc:
        return {
            "errors": [f"Destination Agent failed: {exc}"],
            "notes": ["Destination research failed; no places or weather available."],
        }

    response = result.get("structured_response")
    if not isinstance(response, DestinationResponse):
        return {
            "errors": ["Destination Agent returned no structured result."],
            "notes": ["Destination research produced no usable data."],
        }

    return {
        "places": response.places,
        "weather": response.weather,
        "notes": response.notes,
    }


def _has_research(state: TravelState) -> bool:
    return bool(
        state.get("flight_options")
        or state.get("hotel_options")
        or state.get("places")
        or state.get("weather") is not None
    )


async def itinerary_agent(state: TravelState) -> dict[str, Any]:
    """Run the Itinerary Agent once both research agents have finished."""
    if state.get("itinerary"):
        return {}

    if not _has_research(state):
        return {
            "status": "failed",
            "errors": [
                "Itinerary generation skipped: no research results were available."
            ],
        }

    try:
        agent = await create_itinerary_agent()
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": _itinerary_prompt(state)}]}
        )
    except Exception as exc:
        return {
            "status": "planning",
            "errors": [f"Itinerary Agent failed: {exc}"],
            "notes": ["Itinerary generation failed; the plan has no daily schedule."],
        }

    response = result.get("structured_response")
    if not isinstance(response, ItineraryResponse):
        return {
            "status": "planning",
            "errors": ["Itinerary Agent returned no structured result."],
            "notes": ["Itinerary generation produced no usable schedule."],
        }

    return {
        "status": "planning",
        "itinerary": response.days,
        "notes": response.notes,
    }


def _estimate_total_cost(state: TravelState) -> Decimal | None:
    """Cheapest flight plus cheapest hotel total, only in one known currency."""
    currency = state["request"].currency
    flights = state.get("flight_options", [])
    hotels = state.get("hotel_options", [])

    if any(option.currency != currency for option in flights):
        return None

    hotel_totals = [
        hotel.price_total
        for hotel in hotels
        if hotel.currency == currency and hotel.price_total is not None
    ]
    if len(hotel_totals) != len(hotels):
        return None

    if not flights or not hotel_totals:
        return None

    return min(option.price for option in flights) + min(hotel_totals)


def _missing_data_notes(state: TravelState) -> list[str]:
    notes: list[str] = []
    if not state.get("flight_options"):
        notes.append("No flight options are available for this plan.")
    if not state.get("hotel_options"):
        notes.append("No hotel options are available for this plan.")
    if not state.get("places"):
        notes.append("No attractions or restaurants are available for this plan.")
    if state.get("weather") is None:
        notes.append("No weather forecast is available for this plan.")
    if not state.get("itinerary"):
        notes.append("No day-by-day itinerary could be generated.")
    return notes


def build_travel_plan(state: TravelState) -> TravelPlan:
    """Assemble a TravelPlan from the current state without inventing data."""
    request = state["request"]
    cost = _estimate_total_cost(state)
    notes = [*state.get("notes", []), *_missing_data_notes(state)]
    if cost is None:
        notes.append(
            "Estimated total cost is unavailable: it requires at least one "
            "flight and one hotel priced in the requested currency."
        )
    return TravelPlan(
        request=request,
        flight_options=list(state.get("flight_options", [])),
        hotel_options=list(state.get("hotel_options", [])),
        weather=state.get("weather"),
        places=list(state.get("places", [])),
        itinerary=list(state.get("itinerary", [])),
        estimated_total_cost=cost,
        currency=request.currency,
        notes=notes,
    )


def _is_usable(state: TravelState) -> bool:
    return bool(state.get("itinerary")) or _has_research(state)


def finalize_plan(state: TravelState) -> dict[str, Any]:
    """Validate and assemble the final TravelPlan."""
    if not _is_usable(state):
        return {
            "status": "failed",
            "final_plan": None,
            "errors": ["The workflow could not produce a usable travel plan."],
        }
    return {"final_plan": build_travel_plan(state)}


def _format_plan(plan: TravelPlan) -> str:
    request = plan.request
    lines = [
        f"Travel plan: {request.origin} -> {request.destination}",
        f"Dates: {request.departure_date} to {request.return_date}",
        f"Travellers: {request.adults} adult(s)",
        "",
    ]

    if plan.flight_options:
        lines.append("Flights:")
        for option in plan.flight_options:
            number = option.flight_number or ""
            lines.append(
                f"- {option.airline} {number} {option.departure_airport} -> "
                f"{option.arrival_airport} ({option.price} {option.currency})"
            )

    if plan.hotel_options:
        lines.append("Hotels:")
        for hotel in plan.hotel_options:
            price = (
                f"{hotel.price_total} {hotel.currency}"
                if hotel.price_total is not None
                else "price unavailable"
            )
            lines.append(f"- {hotel.name} ({price})")

    if plan.itinerary:
        lines.append("Itinerary:")
        for day in plan.itinerary:
            lines.append(f"- {day.date}: {day.title}")
            for activity in day.activities:
                when = f"{activity.time} " if activity.time else ""
                lines.append(f"    {when}{activity.name} ({activity.category})")

    if plan.estimated_total_cost is not None:
        lines.append(
            f"Estimated total cost: {plan.estimated_total_cost} {plan.currency}"
        )

    if plan.notes:
        lines.append("Notes:")
        lines.extend(f"- {note}" for note in plan.notes)

    return "\n".join(lines)


def _notification_server_params() -> StdioServerParameters:
    return StdioServerParameters(
        command="uv",
        args=[
            "run",
            "--project",
            str(PROJECT_ROOT),
            "python",
            "-m",
            NOTIFICATION_SERVER_MODULE,
        ],
        env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT / "src")},
    )


async def send_plan_notification(text: str) -> None:
    """Send plan text through the Travel Notification MCP server."""
    async with MCPClient(_notification_server_params()) as client:
        await client.call_tool("send_travel_plan", {"text": text})


async def notify_user(state: TravelState) -> dict[str, Any]:
    """Deliver the completed plan, handling notification failure separately."""
    if state.get("status") == "completed":
        return {}

    plan = state.get("final_plan")
    if plan is None:
        return {
            "status": "failed",
            "errors": ["No travel plan is available to notify."],
        }

    try:
        await send_plan_notification(_format_plan(plan))
    except Exception as exc:
        return {
            "status": "completed",
            "errors": [f"Telegram notification failed: {exc}"],
            "notes": [
                "The travel plan was produced but could not be delivered via Telegram."
            ],
        }

    return {
        "status": "completed",
        "notes": ["The travel plan was sent via Telegram."],
    }
