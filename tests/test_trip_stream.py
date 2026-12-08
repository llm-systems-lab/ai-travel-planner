"""Tests for SSE trip-planning progress streaming (workflow mocked)."""

import asyncio
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from travel_agent.api import streaming
from travel_agent.api.routes import get_graph
from travel_agent.api.streaming import stream_progress
from travel_agent.db.dependencies import get_trip_repository
from travel_agent.db.models import Trip
from travel_agent.main import app
from travel_agent.schemas import TravelPlan, TravelRequest


def request_payload() -> dict[str, Any]:
    return {
        "origin": "Warsaw, Poland",
        "destination": "London, United Kingdom",
        "departure_date": "2026-12-15",
        "return_date": "2026-12-18",
        "adults": 1,
        "interests": ["history", "museums"],
    }


def node(kind: str, name: str) -> dict[str, Any]:
    """A workflow node lifecycle event (as emitted by LangGraph)."""
    return {
        "event": kind,
        "name": name,
        "parent_ids": ["root-run"],
        "metadata": {"langgraph_node": name},
        "data": {},
    }


def nested(name: str, node_name: str) -> dict[str, Any]:
    """An internal runnable under a node (must be filtered out)."""
    return {
        "event": "on_chain_start",
        "name": name,
        "parent_ids": ["root-run", "node-run"],
        "metadata": {"langgraph_node": node_name},
        "data": {},
    }


def chat_model() -> dict[str, Any]:
    return {
        "event": "on_chat_model_start",
        "name": "gemini-3.5",
        "parent_ids": ["node-run"],
        "metadata": {"langgraph_node": "transport_agent"},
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


def happy_path_events(
    plan: TravelPlan, *, notify: bool = False
) -> list[dict[str, Any]]:
    events = [
        node("on_chain_start", "initialize"),
        node("on_chain_end", "initialize"),
        # transport_agent and destination_agent run in parallel.
        node("on_chain_start", "transport_agent"),
        node("on_chain_start", "destination_agent"),
        chat_model(),
        nested("RunnableSequence", "transport_agent"),
        node("on_chain_end", "destination_agent"),
        node("on_chain_end", "transport_agent"),
        node("on_chain_start", "rank_hotels"),
        node("on_chain_end", "rank_hotels"),
        node("on_chain_start", "itinerary_agent"),
        node("on_chain_end", "itinerary_agent"),
        node("on_chain_start", "finalize_plan"),
        node("on_chain_end", "finalize_plan"),
    ]
    if notify:
        events.append(node("on_chain_start", "notify_user"))
        events.append(node("on_chain_end", "notify_user"))
    events.append(root_end({"final_plan": plan, "status": "completed"}))
    return events


class FakeStreamingGraph:
    """Async-generator stand-in for the compiled LangGraph workflow."""

    def __init__(
        self, events: list[dict[str, Any]], error: Exception | None = None
    ) -> None:
        self._events = events
        self._error = error
        self.calls = 0
        self.configs: list[Any] = []
        self.states: list[Any] = []

    async def astream_events(
        self, state: dict[str, Any], config: Any = None, version: str = "v2"
    ) -> Any:
        self.calls += 1
        self.configs.append(config)
        self.states.append(state)
        for event in self._events:
            yield event
        if self._error is not None:
            raise self._error


class FakeGraph:
    """Non-streaming stand-in (kept working alongside the streaming endpoint)."""

    def __init__(self, result: dict[str, Any]) -> None:
        self._result = result
        self.calls = 0

    async def ainvoke(
        self, state: dict[str, Any], config: Any = None
    ) -> dict[str, Any]:
        self.calls += 1
        return self._result


@pytest.fixture
def client(configured_access: Any, auth_headers: dict[str, str]) -> TestClient:
    test_client = TestClient(
        app,
        headers={**auth_headers, "X-Client-ID": "11111111-1111-1111-1111-111111111111"},
    )
    yield test_client
    app.dependency_overrides.clear()


def make_plan() -> TravelPlan:
    return TravelPlan(
        request=TravelRequest.model_validate(request_payload()), currency="EUR"
    )


def parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.split("\n\n"):
        event: str | None = None
        data: str | None = None
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[len("event: ") :]
            elif line.startswith("data: "):
                data = line[len("data: ") :]
        if event is not None and data is not None:
            events.append((event, json.loads(data)))
    return events


def progress_stages(events: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [
        f"{data['stage']}:{data['status']}"
        for name, data in events
        if name == "progress"
    ]


def test_stage_map_covers_every_workflow_node() -> None:
    from travel_agent.graph.builder import build_graph

    node_names = set(build_graph().nodes)

    assert node_names == set(streaming.NODE_STAGE_MAP)
    assert all(
        stage in streaming.STAGE_MESSAGES for stage in streaming.NODE_STAGE_MAP.values()
    )


def test_stream_headers_and_content_type(client: TestClient) -> None:
    fake = FakeStreamingGraph(happy_path_events(make_plan()))
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips/stream", json=request_payload())

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"


def test_stream_starts_with_initializing_progress(client: TestClient) -> None:
    fake = FakeStreamingGraph(happy_path_events(make_plan()))
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips/stream", json=request_payload())
    events = parse_sse(response.text)

    assert events[0][0] == "progress"
    assert events[0][1]["stage"] == "initializing"
    assert events[0][1]["status"] == "started"
    assert events[0][1]["message"]


def test_stream_reports_stage_start_and_completion(client: TestClient) -> None:
    fake = FakeStreamingGraph(happy_path_events(make_plan()))
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips/stream", json=request_payload())
    stages = progress_stages(parse_sse(response.text))

    for stage in (
        "initializing",
        "transport",
        "destination",
        "hotel_selection",
        "itinerary",
        "finalizing",
    ):
        assert f"{stage}:started" in stages
        assert f"{stage}:completed" in stages


def test_stream_reports_parallel_stages_independently(client: TestClient) -> None:
    fake = FakeStreamingGraph(happy_path_events(make_plan()))
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips/stream", json=request_payload())
    stages = progress_stages(parse_sse(response.text))

    # Both parallel nodes start before either finishes: real, not sequential.
    assert stages.index("transport:started") < stages.index("destination:completed")
    assert stages.index("destination:started") < stages.index("transport:completed")


def test_stream_filters_internal_events(client: TestClient) -> None:
    fake = FakeStreamingGraph(happy_path_events(make_plan()))
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips/stream", json=request_payload())

    assert "RunnableSequence" not in response.text
    assert "gemini" not in response.text
    known = set(streaming.NODE_STAGE_MAP.values())
    stages = {
        data["stage"] for name, data in parse_sse(response.text) if name == "progress"
    }
    assert stages and stages <= known


def test_stream_completed_event_contains_flat_plan(client: TestClient) -> None:
    fake = FakeStreamingGraph(happy_path_events(make_plan()))
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips/stream", json=request_payload())
    events = parse_sse(response.text)

    name, data = events[-1]
    assert name == "completed"
    assert data["plan"]["currency"] == "EUR"
    assert data["plan"]["request"]["origin"] == "Warsaw, Poland"
    assert data["plan"]["flight_options"] == []
    assert "final_plan" not in data["plan"]
    # The persisted trip id is an additional field on the existing event.
    assert "trip_id" in data


def test_stream_calls_workflow_once(client: TestClient) -> None:
    fake = FakeStreamingGraph(happy_path_events(make_plan()))
    app.dependency_overrides[get_graph] = lambda: fake

    client.post("/api/v1/trips/stream", json=request_payload())

    assert fake.calls == 1


class RecordingRepository:
    """Captures ``create`` calls without touching a database."""

    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []
        self.ids: list[UUID] = []

    async def create(self, **kwargs: Any) -> Trip:
        self.created.append(kwargs)
        trip = Trip(id=uuid4(), created_at=datetime.now(UTC), **kwargs)
        self.ids.append(trip.id)
        return trip


def test_stream_persists_exactly_one_trip_on_success(client: TestClient) -> None:
    fake = FakeStreamingGraph(happy_path_events(make_plan()))
    app.dependency_overrides[get_graph] = lambda: fake
    repository = RecordingRepository()
    app.dependency_overrides[get_trip_repository] = lambda: repository

    response = client.post("/api/v1/trips/stream", json=request_payload())

    assert response.status_code == 200
    name, data = parse_sse(response.text)[-1]
    assert name == "completed"
    assert len(repository.created) == 1
    saved = repository.created[0]
    assert saved["client_id"] == UUID("11111111-1111-1111-1111-111111111111")
    assert saved["origin"] == "Warsaw, Poland"
    assert saved["destination"] == "London, United Kingdom"
    # The completed event exposes the persisted trip id.
    assert data["trip_id"] == str(repository.ids[0])


def test_stream_completed_has_no_trip_id_without_persistence(
    client: TestClient,
) -> None:
    fake = FakeStreamingGraph(happy_path_events(make_plan()))
    app.dependency_overrides[get_graph] = lambda: fake
    # No repository override: persistence is disabled (conftest default).

    response = client.post("/api/v1/trips/stream", json=request_payload())

    name, data = parse_sse(response.text)[-1]
    assert name == "completed"
    assert data["plan"]["currency"] == "EUR"
    assert data["trip_id"] is None


def test_stream_does_not_persist_without_a_usable_plan(client: TestClient) -> None:
    fake = FakeStreamingGraph([root_end({"status": "failed"})])
    app.dependency_overrides[get_graph] = lambda: fake
    repository = RecordingRepository()
    app.dependency_overrides[get_trip_repository] = lambda: repository

    response = client.post("/api/v1/trips/stream", json=request_payload())

    assert parse_sse(response.text)[-1][0] == "error"
    assert repository.created == []


def test_stream_passes_run_type_metadata(client: TestClient) -> None:
    fake = FakeStreamingGraph(happy_path_events(make_plan()))
    app.dependency_overrides[get_graph] = lambda: fake

    client.post("/api/v1/trips/stream", json=request_payload())

    assert fake.configs[-1]["metadata"]["run_type"] == "pytest"


def test_stream_failure_emits_error_without_details(client: TestClient) -> None:
    fake = FakeStreamingGraph(
        happy_path_events(make_plan()),
        error=RuntimeError("boom: internal-secret-key"),
    )
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips/stream", json=request_payload())
    events = parse_sse(response.text)

    assert events[-1][0] == "error"
    assert events[-1][1]["message"] == "Trip planning failed."
    assert "completed" not in [name for name, _ in events]
    assert "boom" not in response.text
    assert "secret" not in response.text


def test_stream_missing_plan_emits_error(client: TestClient) -> None:
    fake = FakeStreamingGraph([root_end({"final_plan": None, "status": "failed"})])
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips/stream", json=request_payload())
    events = parse_sse(response.text)

    assert events[-1][0] == "error"
    assert events[-1][1]["message"] == "Trip planning failed."
    assert "completed" not in [name for name, _ in events]


def test_stream_notification_stage_only_when_requested(client: TestClient) -> None:
    without = FakeStreamingGraph(happy_path_events(make_plan(), notify=False))
    app.dependency_overrides[get_graph] = lambda: without
    response = client.post("/api/v1/trips/stream", json=request_payload())
    assert "notification:started" not in progress_stages(parse_sse(response.text))

    with_notify = FakeStreamingGraph(happy_path_events(make_plan(), notify=True))
    app.dependency_overrides[get_graph] = lambda: with_notify
    response = client.post("/api/v1/trips/stream", json=request_payload())
    assert "notification:started" in progress_stages(parse_sse(response.text))


def test_non_streaming_endpoint_still_works(client: TestClient) -> None:
    fake = FakeGraph(result={"final_plan": make_plan(), "status": "completed"})
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips", json=request_payload())

    assert response.status_code == 200
    body = response.json()
    # The non-streaming endpoint now returns the saved trip record (id + plan).
    assert body["id"] is None
    assert body["plan"]["currency"] == "EUR"
    assert fake.calls == 1


@pytest.mark.asyncio
async def test_stream_progress_closes_workflow_on_cancellation() -> None:
    closed = {"value": False}

    async def agen() -> Any:
        try:
            yield node("on_chain_start", "initialize")
            await asyncio.sleep(10)
        finally:
            closed["value"] = True

    class Fake:
        def astream_events(self, state: Any, config: Any = None, version: str = "v2"):
            return agen()

    generator = stream_progress(Fake(), {}, {})
    first = await generator.__anext__()
    assert "initializing" in first

    await generator.aclose()

    assert closed["value"] is True


@pytest.mark.asyncio
async def test_stream_progress_emits_keepalive_while_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(streaming, "KEEPALIVE_SECONDS", 0.01)

    async def agen() -> Any:
        await asyncio.sleep(0.05)
        yield node("on_chain_end", "initialize")
        yield root_end({"final_plan": make_plan()})

    class Fake:
        def astream_events(self, state: Any, config: Any = None, version: str = "v2"):
            return agen()

    chunks = [chunk async for chunk in stream_progress(Fake(), {}, {})]

    assert streaming.KEEPALIVE_COMMENT in chunks
    assert chunks[-1].startswith("event: completed")
