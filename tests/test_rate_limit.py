"""Tests for the in-memory trip-generation rate limit.

Covers the limiter itself (limit, rolling window, retry-after), the REST and SSE
endpoints sharing one per-client quota, failed attempts counting, per-client
isolation, and a real concurrent burst. All workflow and provider calls are
mocked; no network or database is used.
"""

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from travel_agent.api import concurrency, rate_limit
from travel_agent.api.rate_limit import (
    GENERATION_LIMIT,
    RATE_LIMIT_DETAIL,
    RateLimiter,
)
from travel_agent.api.routes import get_graph
from travel_agent.main import app
from travel_agent.schemas import TravelPlan, TravelRequest

CLIENT_ID = "22222222-2222-2222-2222-222222222222"
OTHER_CLIENT_ID = "33333333-3333-3333-3333-333333333333"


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


def root_end(output: dict[str, Any]) -> dict[str, Any]:
    return {
        "event": "on_chain_end",
        "name": "LangGraph",
        "parent_ids": [],
        "metadata": {},
        "data": {"output": output},
    }


class FakeGraph:
    """A workflow that supports both the REST and SSE entry points."""

    def __init__(self, *, error: Exception | None = None) -> None:
        self._error = error
        self.calls = 0

    async def ainvoke(
        self, state: dict[str, Any], config: Any = None
    ) -> dict[str, Any]:
        self.calls += 1
        if self._error is not None:
            raise self._error
        return {"final_plan": make_plan(), "status": "completed"}

    async def astream_events(
        self, state: dict[str, Any], config: Any = None, version: str = "v2"
    ) -> Any:
        self.calls += 1
        yield root_end({"final_plan": make_plan(), "status": "completed"})


class SlowGraph(FakeGraph):
    """A workflow that yields control mid-run so requests truly interleave."""

    async def ainvoke(
        self, state: dict[str, Any], config: Any = None
    ) -> dict[str, Any]:
        self.calls += 1
        await asyncio.sleep(0.01)
        return {"final_plan": make_plan(), "status": "completed"}


@pytest.fixture(autouse=True)
def _fresh_workflow_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give every test an isolated, unlocked shared semaphore."""
    monkeypatch.setattr(concurrency, "_workflow_semaphore", asyncio.Semaphore(1))


@pytest.fixture
def client(
    configured_access: Any, auth_headers: dict[str, str]
) -> Iterator[TestClient]:
    with TestClient(app, headers={**auth_headers, "X-Client-ID": CLIENT_ID}) as tc:
        yield tc
    app.dependency_overrides.clear()


# --- RateLimiter unit tests --------------------------------------------------


def test_limiter_allows_limit_then_denies() -> None:
    limiter = RateLimiter(limit=5, window_seconds=3600, clock=lambda: 0.0)

    for _ in range(5):
        assert limiter.check("client").allowed is True

    decision = limiter.check("client")
    assert decision.allowed is False
    assert decision.retry_after >= 1


def test_limiter_rolling_window_expires() -> None:
    now = {"t": 1000.0}
    limiter = RateLimiter(limit=5, window_seconds=60, clock=lambda: now["t"])

    for _ in range(5):
        assert limiter.check("client").allowed is True
    assert limiter.check("client").allowed is False

    now["t"] += 61  # the oldest attempts have left the window
    assert limiter.check("client").allowed is True


def test_limiter_tracks_clients_independently() -> None:
    limiter = RateLimiter(limit=1, window_seconds=3600, clock=lambda: 0.0)

    assert limiter.check("a").allowed is True
    assert limiter.check("a").allowed is False
    assert limiter.check("b").allowed is True


def test_limiter_reclaims_idle_clients() -> None:
    now = {"t": 0.0}
    limiter = RateLimiter(limit=5, window_seconds=60, clock=lambda: now["t"])

    for index in range(50):
        assert limiter.check(f"client-{index}").allowed is True
    assert len(limiter._attempts) == 50

    now["t"] += 61  # every previous attempt has left the window
    assert limiter.check("fresh").allowed is True

    assert len(limiter._attempts) == 1


# --- REST endpoint -----------------------------------------------------------


def test_create_trip_returns_429_after_limit(client: TestClient) -> None:
    app.dependency_overrides[get_graph] = lambda: FakeGraph()

    for _ in range(GENERATION_LIMIT):
        assert client.post("/api/v1/trips", json=request_payload()).status_code == 200

    response = client.post("/api/v1/trips", json=request_payload())

    assert response.status_code == 429
    assert response.json()["detail"] == RATE_LIMIT_DETAIL
    assert response.headers["Retry-After"].isdigit()
    assert int(response.headers["Retry-After"]) >= 1


def test_failed_attempts_count_toward_limit(client: TestClient) -> None:
    app.dependency_overrides[get_graph] = lambda: FakeGraph(error=RuntimeError("boom"))

    for _ in range(GENERATION_LIMIT):
        assert client.post("/api/v1/trips", json=request_payload()).status_code == 502

    assert client.post("/api/v1/trips", json=request_payload()).status_code == 429


def test_busy_503_does_not_consume_quota(client: TestClient) -> None:
    assert asyncio.run(concurrency.acquire_workflow()) is True
    app.dependency_overrides[get_graph] = lambda: FakeGraph()

    for _ in range(GENERATION_LIMIT + 2):
        assert client.post("/api/v1/trips", json=request_payload()).status_code == 503

    concurrency.release_workflow()

    # The full quota is still available: no busy 503 counted as an attempt.
    for _ in range(GENERATION_LIMIT):
        assert client.post("/api/v1/trips", json=request_payload()).status_code == 200
    assert client.post("/api/v1/trips", json=request_payload()).status_code == 429


def test_other_client_id_has_separate_quota(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    app.dependency_overrides[get_graph] = lambda: FakeGraph()

    for _ in range(GENERATION_LIMIT):
        assert client.post("/api/v1/trips", json=request_payload()).status_code == 200
    assert client.post("/api/v1/trips", json=request_payload()).status_code == 429

    with TestClient(
        app, headers={**auth_headers, "X-Client-ID": OTHER_CLIENT_ID}
    ) as other:
        assert other.post("/api/v1/trips", json=request_payload()).status_code == 200


# --- Shared REST / SSE quota -------------------------------------------------


def test_rest_and_stream_share_one_quota(client: TestClient) -> None:
    app.dependency_overrides[get_graph] = lambda: FakeGraph()

    assert client.post("/api/v1/trips", json=request_payload()).status_code == 200
    assert client.post("/api/v1/trips", json=request_payload()).status_code == 200

    streamed = client.post("/api/v1/trips/stream", json=request_payload())
    assert streamed.status_code == 200
    assert "event: completed" in streamed.text

    assert client.post("/api/v1/trips", json=request_payload()).status_code == 200
    assert (
        client.post("/api/v1/trips/stream", json=request_payload()).status_code == 200
    )

    # The sixth attempt, on either endpoint, is rejected.
    sixth = client.post("/api/v1/trips/stream", json=request_payload())
    assert sixth.status_code == 429
    assert sixth.json()["detail"] == RATE_LIMIT_DETAIL


def test_stream_is_rate_limited(client: TestClient) -> None:
    app.dependency_overrides[get_graph] = lambda: FakeGraph()

    for _ in range(GENERATION_LIMIT):
        response = client.post("/api/v1/trips/stream", json=request_payload())
        assert response.status_code == 200

    response = client.post("/api/v1/trips/stream", json=request_payload())
    assert response.status_code == 429
    assert response.headers["Retry-After"].isdigit()


# --- Real concurrency --------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_requests_allow_only_limit(
    configured_access: Any,
    auth_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Widen the semaphore so it does not interfere: this isolates the rate limit
    # under genuinely interleaved, concurrent requests.
    monkeypatch.setattr(concurrency, "_workflow_semaphore", asyncio.Semaphore(100))
    app.dependency_overrides[get_graph] = lambda: SlowGraph()
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(
            transport=transport,
            base_url="http://test",
            headers={**auth_headers, "X-Client-ID": CLIENT_ID},
        ) as ac:
            responses = await asyncio.gather(
                *(
                    ac.post("/api/v1/trips", json=request_payload())
                    for _ in range(GENERATION_LIMIT + 3)
                )
            )
    finally:
        app.dependency_overrides.pop(get_graph, None)

    statuses = [response.status_code for response in responses]
    assert statuses.count(200) == GENERATION_LIMIT
    assert statuses.count(429) == 3


def test_limiter_default_matches_generation_limit() -> None:
    assert rate_limit.GENERATION_LIMIT == GENERATION_LIMIT == 5
    assert rate_limit.GENERATION_WINDOW_SECONDS == 3600
