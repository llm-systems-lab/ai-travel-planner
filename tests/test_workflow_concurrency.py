"""Tests for the shared single-workflow concurrency limit.

Exercises the REST and SSE endpoints (503 when busy, slot release on success,
failure and cancellation) and a real concurrent pair of requests. All workflow
and provider calls are mocked; no network or database is used.
"""

import asyncio
import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from travel_agent.api import concurrency, streaming
from travel_agent.api.concurrency import PLANNING_BUSY_DETAIL
from travel_agent.api.routes import get_geoapify_client, get_graph
from travel_agent.main import app
from travel_agent.schemas import TravelPlan, TravelRequest

CLIENT_ID = "11111111-1111-1111-1111-111111111111"


def request_payload() -> dict[str, Any]:
    return {
        "origin": "Warsaw, Poland",
        "destination": "London, United Kingdom",
        "departure_date": "2026-12-15",
        "return_date": "2026-12-18",
        "adults": 1,
    }


def make_plan() -> TravelPlan:
    return TravelPlan(
        request=TravelRequest.model_validate(request_payload()), currency="EUR"
    )


@pytest.fixture(autouse=True)
def _fresh_workflow_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give every test an isolated, unlocked shared semaphore."""
    monkeypatch.setattr(concurrency, "_workflow_semaphore", asyncio.Semaphore(1))


@pytest.fixture
def client(
    configured_access: Any, auth_headers: dict[str, str]
) -> Iterator[TestClient]:
    test_client = TestClient(app, headers={**auth_headers, "X-Client-ID": CLIENT_ID})
    yield test_client
    app.dependency_overrides.clear()


def occupy_slot() -> None:
    """Simulate an in-flight workflow by holding the shared slot."""
    assert asyncio.run(concurrency.acquire_workflow()) is True
    assert concurrency._workflow_semaphore.locked() is True


class FakeGraph:
    def __init__(
        self,
        result: dict[str, Any] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._result = result
        self._error = error
        self.calls = 0

    async def ainvoke(
        self, state: dict[str, Any], config: Any = None
    ) -> dict[str, Any]:
        self.calls += 1
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


def node(kind: str, name: str) -> dict[str, Any]:
    return {
        "event": kind,
        "name": name,
        "parent_ids": ["root-run"],
        "metadata": {"langgraph_node": name},
        "data": {},
    }


def root_end(output: dict[str, Any]) -> dict[str, Any]:
    return {
        "event": "on_chain_end",
        "name": "LangGraph",
        "parent_ids": [],
        "metadata": {},
        "data": {"output": output},
    }


class FakeStreamingGraph:
    def __init__(self, events: list[dict[str, Any]]) -> None:
        self._events = events
        self.calls = 0

    async def astream_events(
        self, state: dict[str, Any], config: Any = None, version: str = "v2"
    ) -> Any:
        self.calls += 1
        for event in self._events:
            yield event


# --- REST endpoint -----------------------------------------------------------


def test_create_trip_returns_503_when_workflow_busy(client: TestClient) -> None:
    occupy_slot()
    fake = FakeGraph(result={"final_plan": make_plan(), "status": "completed"})
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips", json=request_payload())

    assert response.status_code == 503
    assert response.json()["detail"] == PLANNING_BUSY_DETAIL
    assert fake.calls == 0  # never started


def test_create_trip_releases_slot_on_success(client: TestClient) -> None:
    app.dependency_overrides[get_graph] = lambda: FakeGraph(
        result={"final_plan": make_plan(), "status": "completed"}
    )

    response = client.post("/api/v1/trips", json=request_payload())

    assert response.status_code == 200
    assert concurrency._workflow_semaphore.locked() is False


def test_create_trip_releases_slot_on_failure(client: TestClient) -> None:
    app.dependency_overrides[get_graph] = lambda: FakeGraph(error=RuntimeError("boom"))

    response = client.post("/api/v1/trips", json=request_payload())

    assert response.status_code == 502
    assert concurrency._workflow_semaphore.locked() is False


def test_create_trip_slot_is_free_again_after_rejection(client: TestClient) -> None:
    occupy_slot()
    app.dependency_overrides[get_graph] = lambda: FakeGraph(
        result={"final_plan": make_plan(), "status": "completed"}
    )

    assert client.post("/api/v1/trips", json=request_payload()).status_code == 503

    concurrency.release_workflow()
    assert client.post("/api/v1/trips", json=request_payload()).status_code == 200


# --- SSE endpoint ------------------------------------------------------------


def test_stream_returns_503_when_workflow_busy(client: TestClient) -> None:
    occupy_slot()
    fake = FakeStreamingGraph([root_end({"final_plan": make_plan()})])
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips/stream", json=request_payload())

    assert response.status_code == 503
    assert response.json()["detail"] == PLANNING_BUSY_DETAIL
    assert fake.calls == 0  # streaming never began


def test_stream_releases_slot_after_completion(client: TestClient) -> None:
    fake = FakeStreamingGraph(
        [
            node("on_chain_start", "initialize"),
            node("on_chain_end", "initialize"),
            root_end({"final_plan": make_plan(), "status": "completed"}),
        ]
    )
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips/stream", json=request_payload())

    assert response.status_code == 200
    assert "event: completed" in response.text
    assert concurrency._workflow_semaphore.locked() is False


# --- Shared slot across both endpoints and unrelated requests ----------------


def test_slot_is_shared_between_endpoints(client: TestClient) -> None:
    occupy_slot()
    app.dependency_overrides[get_graph] = lambda: FakeStreamingGraph(
        [root_end({"final_plan": make_plan()})]
    )

    # A running REST workflow would equally block the SSE endpoint: the same slot.
    assert (
        client.post("/api/v1/trips/stream", json=request_payload()).status_code == 503
    )


class FakeGeoapifyClient:
    async def autocomplete_cities(self, text: str, limit: int) -> dict[str, Any]:
        return {"type": "FeatureCollection", "features": []}

    async def aclose(self) -> None:  # pragma: no cover - nothing to close
        return None


def test_unrelated_requests_are_not_blocked_while_busy(client: TestClient) -> None:
    occupy_slot()
    app.dependency_overrides[get_geoapify_client] = lambda: FakeGeoapifyClient()

    response = client.get("/api/v1/places/cities", params={"text": "Par"})

    # The occupied workflow slot does not gate reads/listings.
    assert response.status_code == 200


# --- Real concurrency --------------------------------------------------------


class BlockingGraph:
    """A workflow that blocks until released, to hold the slot mid-flight."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.resume = asyncio.Event()
        self.calls = 0

    async def ainvoke(
        self, state: dict[str, Any], config: Any = None
    ) -> dict[str, Any]:
        self.calls += 1
        self.started.set()
        await self.resume.wait()
        return {"final_plan": make_plan(), "status": "completed"}


@pytest.mark.asyncio
async def test_concurrent_requests_only_one_runs(
    configured_access: Any, auth_headers: dict[str, str]
) -> None:
    fake = BlockingGraph()
    app.dependency_overrides[get_graph] = lambda: fake
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(
            transport=transport,
            base_url="http://test",
            headers={**auth_headers, "X-Client-ID": CLIENT_ID},
        ) as ac:
            first = asyncio.create_task(
                ac.post("/api/v1/trips", json=request_payload())
            )
            await asyncio.wait_for(fake.started.wait(), timeout=5)

            second = await ac.post("/api/v1/trips", json=request_payload())
            assert second.status_code == 503
            assert second.json()["detail"] == PLANNING_BUSY_DETAIL

            fake.resume.set()
            first_response = await asyncio.wait_for(first, timeout=5)
            assert first_response.status_code == 200
            assert fake.calls == 1
    finally:
        app.dependency_overrides.pop(get_graph, None)

    assert concurrency._workflow_semaphore.locked() is False


# --- Cancellation ------------------------------------------------------------


@pytest.mark.asyncio
async def test_stream_releases_slot_on_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert await concurrency.acquire_workflow()

    async def agen() -> Any:
        try:
            yield node("on_chain_start", "initialize")
            await asyncio.sleep(10)
        finally:
            pass

    class Fake:
        def astream_events(
            self, state: Any, config: Any = None, version: str = "v2"
        ) -> Any:
            return agen()

    generator = streaming.stream_progress(
        Fake(), {}, {}, on_release=concurrency.release_workflow
    )
    first = await generator.__anext__()
    assert "initializing" in first
    assert concurrency._workflow_semaphore.locked() is True

    await generator.aclose()

    assert concurrency._workflow_semaphore.locked() is False


@pytest.mark.asyncio
async def test_stream_releases_slot_when_astream_events_raises_synchronously() -> None:
    assert await concurrency.acquire_workflow()

    class RaisingGraph:
        def astream_events(
            self, state: Any, config: Any = None, version: str = "v2"
        ) -> Any:
            raise RuntimeError("boom: synchronous creation failure")

    chunks = [
        chunk
        async for chunk in streaming.stream_progress(
            RaisingGraph(), {}, {}, on_release=concurrency.release_workflow
        )
    ]

    assert len(chunks) == 1
    assert chunks[0].startswith("event: error")
    assert concurrency._workflow_semaphore.locked() is False


@pytest.mark.asyncio
async def test_stream_skips_release_when_no_callback() -> None:
    async def agen() -> Any:
        yield root_end({"final_plan": make_plan()})

    class Fake:
        def astream_events(
            self, state: Any, config: Any = None, version: str = "v2"
        ) -> Any:
            return agen()

    chunks = [chunk async for chunk in streaming.stream_progress(Fake(), {}, {})]

    assert json.loads(chunks[-1].split("data: ", 1)[1])["plan"]["currency"] == "EUR"
