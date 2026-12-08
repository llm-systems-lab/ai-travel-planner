"""Process-wide concurrency limit for trip-planning workflows.

A single shared semaphore permits only one LangGraph workflow to execute at a
time across both the REST (``POST /trips``) and SSE (``POST /trips/stream``)
endpoints. This protects the memory-constrained (Render) instance from running
several expensive workflows concurrently.

The limit is *non-blocking*: a caller that cannot acquire the slot immediately
is told to retry rather than queued. Acquisition happens right before workflow
execution and is released on success, failure, or client cancellation; unrelated
requests (e.g. reading saved trips) never touch the semaphore.
"""

from __future__ import annotations

import asyncio

PLANNING_BUSY_DETAIL = (
    "Another trip is already being planned. Please try again in a moment."
)

# Exactly one workflow may run at a time; shared by both endpoints.
_workflow_semaphore = asyncio.Semaphore(1)


async def acquire_workflow() -> bool:
    """Reserve the single workflow slot without waiting.

    Returns ``True`` when the slot was acquired; the caller must call
    :func:`release_workflow` afterwards. Returns ``False`` immediately when a
    workflow is already running (never queues).
    """
    if _workflow_semaphore.locked():
        return False
    # Unlocked: ``acquire()`` completes without suspending, so the check above
    # and the decrement are atomic within the single application event loop.
    await _workflow_semaphore.acquire()
    return True


def release_workflow() -> None:
    """Release the workflow slot acquired by :func:`acquire_workflow`."""
    _workflow_semaphore.release()
