"""Placeholder node implementations for the Travel Planner graph.

These nodes define the workflow skeleton only. They do not call any external
APIs, LLMs, MCP tools, or Telegram; the real agent logic is implemented later.
"""

from travel_agent.state import TravelState


def initialize(state: TravelState) -> dict[str, object]:
    """Prepare the workflow and mark the search phase as started."""
    return {"status": "searching"}


def transport_agent(state: TravelState) -> dict[str, object]:
    """Placeholder for future flight and hotel research."""
    return {
        "notes": ["Transport agent: flight and hotel research not implemented yet."]
    }


def destination_agent(state: TravelState) -> dict[str, object]:
    """Placeholder for future attractions, restaurants and weather research."""
    return {
        "notes": [
            "Destination agent: attractions, restaurants and weather not "
            "implemented yet."
        ]
    }


def itinerary_agent(state: TravelState) -> dict[str, object]:
    """Placeholder for future itinerary generation."""
    return {
        "status": "planning",
        "notes": ["Itinerary agent: itinerary generation not implemented yet."],
    }


def notify_user(state: TravelState) -> dict[str, object]:
    """Placeholder for future Telegram notification."""
    return {
        "status": "completed",
        "notes": ["Notify user: Telegram notification not implemented yet."],
    }
