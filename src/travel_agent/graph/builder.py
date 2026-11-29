"""Graph construction for the Travel Planner workflow."""

from langgraph.graph import END, START, StateGraph

from travel_agent.graph.nodes import (
    destination_agent,
    initialize,
    itinerary_agent,
    notify_user,
    transport_agent,
)
from travel_agent.state import TravelState


def build_graph() -> StateGraph[TravelState]:
    """Build the Travel Planner workflow graph.

    ``transport_agent`` and ``destination_agent`` run in parallel after
    ``initialize``; ``itinerary_agent`` waits for both via a multi-source edge,
    then ``notify_user`` runs before ``END``.
    """
    graph: StateGraph[TravelState] = StateGraph(TravelState)

    graph.add_node("initialize", initialize)
    graph.add_node("transport_agent", transport_agent)
    graph.add_node("destination_agent", destination_agent)
    graph.add_node("itinerary_agent", itinerary_agent)
    graph.add_node("notify_user", notify_user)

    graph.add_edge(START, "initialize")
    graph.add_edge("initialize", "transport_agent")
    graph.add_edge("initialize", "destination_agent")
    graph.add_edge(["transport_agent", "destination_agent"], "itinerary_agent")
    graph.add_edge("itinerary_agent", "notify_user")
    graph.add_edge("notify_user", END)

    return graph
