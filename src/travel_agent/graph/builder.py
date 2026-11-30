"""Graph construction for the Travel Planner workflow."""

from langgraph.graph import END, START, StateGraph

from travel_agent.graph.nodes import (
    destination_agent,
    finalize_plan,
    initialize,
    itinerary_agent,
    notify_user,
    rank_hotels,
    transport_agent,
)
from travel_agent.state import TravelState


def _route_after_finalize(state: TravelState) -> str:
    """Notify only when a usable plan exists and a recipient was provided.

    A missing ``telegram_chat_id`` skips the notification node entirely, so the
    server-side configured chat ID is never used as a fallback for API requests.
    """
    request = state.get("request")
    chat_id = getattr(request, "telegram_chat_id", None)
    if state.get("final_plan") is not None and chat_id:
        return "notify_user"
    return END


def build_graph() -> StateGraph[TravelState]:
    """Build the Travel Planner workflow graph.

    ``transport_agent`` and ``destination_agent`` run in parallel after
    ``initialize``; ``itinerary_agent`` waits for both via a multi-source edge,
    ``finalize_plan`` assembles the :class:`TravelPlan`, and ``notify_user``
    delivers it before ``END`` (unless no usable plan could be produced).
    """
    graph: StateGraph[TravelState] = StateGraph(TravelState)

    graph.add_node("initialize", initialize)
    graph.add_node("transport_agent", transport_agent)
    graph.add_node("destination_agent", destination_agent)
    graph.add_node("rank_hotels", rank_hotels)
    graph.add_node("itinerary_agent", itinerary_agent)
    graph.add_node("finalize_plan", finalize_plan)
    graph.add_node("notify_user", notify_user)

    graph.add_edge(START, "initialize")
    graph.add_edge("initialize", "transport_agent")
    graph.add_edge("initialize", "destination_agent")
    graph.add_edge(["transport_agent", "destination_agent"], "rank_hotels")
    graph.add_edge("rank_hotels", "itinerary_agent")
    graph.add_edge("itinerary_agent", "finalize_plan")
    graph.add_conditional_edges(
        "finalize_plan",
        _route_after_finalize,
        {"notify_user": "notify_user", END: END},
    )
    graph.add_edge("notify_user", END)

    return graph
