"""Server-Sent Events progress streaming for the trip planning workflow.

Streams real LangGraph node lifecycle events (``on_chain_start`` /
``on_chain_end``) as user-facing progress, then the final flat ``TravelPlan``.
Only the workflow's own node events are surfaced; internal LLM and tool events
are ignored. Parallel nodes are reported independently as they actually run.
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any
from uuid import UUID

from travel_agent.schemas import TravelPlan

logger = logging.getLogger(__name__)

PLANNING_FAILED_MESSAGE = "Trip planning failed."

# A lightweight keepalive comment (not progress) so long node runs do not let an
# idle proxy drop the connection. SSE comments start with a colon.
KEEPALIVE_SECONDS = 15.0
KEEPALIVE_COMMENT = ": keep-alive\n\n"

# Map the workflow node names to stable, user-facing stage identifiers.
NODE_STAGE_MAP: dict[str, str] = {
    "initialize": "initializing",
    "transport_agent": "transport",
    "destination_agent": "destination",
    "rank_hotels": "hotel_selection",
    "itinerary_agent": "itinerary",
    "finalize_plan": "finalizing",
    "notify_user": "notification",
}

# Meaningful user-facing descriptions for each stage transition.
STAGE_MESSAGES: dict[str, dict[str, str]] = {
    "initializing": {
        "started": "Preparing your trip request…",
        "completed": "Trip request ready.",
    },
    "transport": {
        "started": "Searching for flights…",
        "completed": "Flight search completed.",
    },
    "destination": {
        "started": "Researching the destination and places…",
        "completed": "Destination research completed.",
    },
    "hotel_selection": {
        "started": "Ranking and selecting hotels…",
        "completed": "Hotel selection completed.",
    },
    "itinerary": {
        "started": "Generating your daily itinerary…",
        "completed": "Daily itinerary ready.",
    },
    "finalizing": {
        "started": "Assembling your travel plan…",
        "completed": "Travel plan assembled.",
    },
    "notification": {
        "started": "Sending your trip notification…",
        "completed": "Trip notification sent.",
    },
}


def sse_event(event: str, data: dict[str, Any]) -> str:
    """Format a single SSE event with a JSON payload."""
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


def progress_event(stage: str, status: str) -> str:
    """Format a ``progress`` event for a stage transition."""
    message = STAGE_MESSAGES.get(stage, {}).get(status, stage)
    return sse_event("progress", {"stage": stage, "status": status, "message": message})


def _stage_transition(event: dict[str, Any]) -> tuple[str, str] | None:
    """Return ``(stage, status)`` for a workflow node lifecycle event, else None."""
    kind = event.get("event")
    if kind not in ("on_chain_start", "on_chain_end"):
        return None
    name = event.get("name")
    if not isinstance(name, str):
        return None
    stage = NODE_STAGE_MAP.get(name)
    if stage is None:
        # Not a workflow node: an internal runnable, an LLM/tool run, or the root.
        return None
    metadata = event.get("metadata")
    if isinstance(metadata, dict):
        node = metadata.get("langgraph_node")
        if isinstance(node, str) and node != name:
            # A runnable nested inside a node must not masquerade as the node.
            return None
    status = "started" if kind == "on_chain_start" else "completed"
    return stage, status


def _final_state(event: dict[str, Any]) -> dict[str, Any] | None:
    """Return the final workflow state from the root completion event, else None."""
    if event.get("event") != "on_chain_end":
        return None
    if event.get("parent_ids"):
        return None
    output = (event.get("data") or {}).get("output")
    return output if isinstance(output, dict) else None


async def _dispose(agen: Any, pending: "asyncio.Future[Any] | None") -> None:
    """Cancel a pending read and close the underlying event stream."""
    if pending is not None and not pending.done():
        pending.cancel()
        with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration):
            await pending
    aclose = getattr(agen, "aclose", None)
    if aclose is not None:
        with contextlib.suppress(Exception, asyncio.CancelledError):
            await aclose()


async def stream_progress(
    workflow: Any,
    state: dict[str, Any],
    config: dict[str, Any],
    on_completed: Callable[[TravelPlan], Awaitable[UUID | None]] | None = None,
    on_release: Callable[[], None] | None = None,
) -> AsyncIterator[str]:
    """Yield SSE strings for a workflow run: progress, then completed or error.

    Uses LangGraph's native ``astream_events`` so progress reflects real node
    execution (including parallel nodes). The underlying stream is always closed
    when the client stops consuming, so a disconnect does not leave the workflow
    running. No retries are performed and no exception details are exposed.

    ``on_completed`` (optional) runs exactly once with the finished plan, before
    the ``completed`` event is sent, so the plan is stored before the client sees
    success; it returns the persisted trip id (or ``None`` when not persisted),
    which is added to the ``completed`` event. A failure in it is logged and never
    becomes an ``error`` event.

    ``on_release`` (optional) is invoked exactly once when the stream ends,
    fails, or is cancelled, so the caller's workflow concurrency slot is always
    freed (including on client disconnect). It runs before persistence.
    """
    agen: Any = None
    pending: asyncio.Future[Any] | None = None
    final_state: dict[str, Any] | None = None
    try:
        agen = workflow.astream_events(state, config, version="v2")
        iterator = agen.__aiter__()
        while True:
            if pending is None:
                pending = asyncio.ensure_future(iterator.__anext__())
            done, _ = await asyncio.wait({pending}, timeout=KEEPALIVE_SECONDS)
            if not done:
                yield KEEPALIVE_COMMENT
                continue
            future, pending = pending, None
            try:
                event = future.result()
            except StopAsyncIteration:
                break
            if not isinstance(event, dict):
                continue
            transition = _stage_transition(event)
            if transition is not None:
                yield progress_event(*transition)
            output = _final_state(event)
            if output is not None:
                final_state = output
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Trip planning progress stream failed.")
        yield sse_event("error", {"message": PLANNING_FAILED_MESSAGE})
        return
    finally:
        if agen is not None:
            await _dispose(agen, pending)
        if on_release is not None:
            on_release()

    plan = final_state.get("final_plan") if final_state is not None else None
    if isinstance(plan, TravelPlan):
        trip_id: UUID | None = None
        if on_completed is not None:
            try:
                trip_id = await on_completed(plan)
            except Exception:
                logger.exception("Trip persistence callback failed.")
        yield sse_event(
            "completed",
            {
                "plan": plan.model_dump(mode="json"),
                "trip_id": str(trip_id) if trip_id is not None else None,
            },
        )
    else:
        logger.warning("Trip planning stream finished without a usable plan.")
        yield sse_event("error", {"message": PLANNING_FAILED_MESSAGE})
