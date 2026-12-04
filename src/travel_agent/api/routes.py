"""Travel planning REST API routes."""

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse

from travel_agent.api.streaming import stream_progress
from travel_agent.graph import graph as compiled_graph
from travel_agent.schemas import TravelPlan, TravelRequest
from travel_agent.state import create_initial_state
from travel_agent.tracing import run_config

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["trips"])

PLANNING_FAILED_DETAIL = "Travel planning failed. Please try again later."


def get_graph() -> Any:
    """Return the compiled Travel Planner LangGraph workflow.

    Exposed as a FastAPI dependency so tests can override it with a fake graph
    without touching the real one.
    """
    return compiled_graph


@router.post("/trips", response_model=TravelPlan)
async def create_trip(
    request: TravelRequest,
    workflow: Annotated[Any, Depends(get_graph)],
) -> TravelPlan:
    """Plan a trip and return the resulting :class:`TravelPlan`.

    Runs the existing LangGraph workflow asynchronously. The workflow itself
    delivers the plan via Telegram when appropriate, so this endpoint never
    sends a notification on its own. Provider and planning failures are reported
    as a generic ``502`` without exposing internal details.
    """
    config = run_config()
    try:
        result = await workflow.ainvoke(create_initial_state(request), config)
    except Exception:
        logger.exception("Travel planning workflow raised an unexpected error.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=PLANNING_FAILED_DETAIL,
        ) from None

    plan = result.get("final_plan") if isinstance(result, dict) else None
    if not isinstance(plan, TravelPlan):
        logger.warning(
            "Travel planning produced no usable plan (status=%s).",
            result.get("status") if isinstance(result, dict) else "unknown",
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=PLANNING_FAILED_DETAIL,
        ) from None
    return plan


@router.post("/trips/stream")
async def stream_trip(
    request: TravelRequest,
    workflow: Annotated[Any, Depends(get_graph)],
) -> StreamingResponse:
    """Stream trip planning progress as Server-Sent Events.

    Accepts the same body as ``POST /api/v1/trips`` and runs the identical
    workflow once, emitting ``progress`` events from real LangGraph node
    lifecycle events, then a ``completed`` event with the flat ``TravelPlan`` (or
    an ``error`` event on failure). The non-streaming endpoint is unchanged.
    """
    state = create_initial_state(request)
    config = run_config()
    return StreamingResponse(
        stream_progress(workflow, state, config),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
