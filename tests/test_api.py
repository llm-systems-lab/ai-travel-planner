"""Tests for the travel planning REST API (graph mocked; no external calls)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from travel_agent.api.routes import PLANNING_FAILED_DETAIL, get_graph
from travel_agent.graph import graph as compiled_graph
from travel_agent.main import app
from travel_agent.schemas import (
    ItineraryActivity,
    ItineraryDay,
    Place,
    TravelPlan,
    TravelRequest,
)


def request_payload() -> dict[str, Any]:
    return {
        "origin": "Warsaw, Poland",
        "destination": "London, United Kingdom",
        "departure_date": "2026-12-15",
        "return_date": "2026-12-18",
        "adults": 1,
        "interests": ["history", "museums"],
    }


class FakeGraph:
    """Minimal stand-in for the compiled LangGraph workflow."""

    def __init__(
        self,
        result: dict[str, Any] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._result = result
        self._error = error
        self.calls = 0
        self.configs: list[Any] = []

    async def ainvoke(
        self, state: dict[str, Any], config: Any = None
    ) -> dict[str, Any]:
        self.calls += 1
        self.configs.append(config)
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


@pytest.fixture
def client() -> TestClient:
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


def test_get_graph_returns_the_compiled_workflow() -> None:
    assert get_graph() is compiled_graph


def test_create_trip_success(client: TestClient) -> None:
    request = TravelRequest.model_validate(request_payload())
    plan = TravelPlan(request=request, currency="EUR")
    fake = FakeGraph(result={"final_plan": plan, "status": "completed"})
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips", json=request_payload())

    assert response.status_code == 200
    body = response.json()
    assert body["currency"] == "EUR"
    assert body["request"]["origin"] == "Warsaw, Poland"
    assert body["request"]["adults"] == 1
    assert body["flight_options"] == []
    assert body["itinerary"] == []
    assert fake.calls == 1


def test_create_trip_passes_run_type_metadata(client: TestClient) -> None:
    request = TravelRequest.model_validate(request_payload())
    fake = FakeGraph(result={"final_plan": TravelPlan(request=request, currency="EUR")})
    app.dependency_overrides[get_graph] = lambda: fake

    client.post("/api/v1/trips", json=request_payload())

    assert fake.configs[-1]["metadata"]["run_type"] == "pytest"


def test_create_trip_serializes_full_plan(client: TestClient) -> None:
    request = TravelRequest.model_validate(request_payload())
    plan = TravelPlan(
        request=request,
        currency="EUR",
        notes=["The travel plan was sent via Telegram."],
        places=[
            Place(
                name="British Museum",
                category="entertainment.museum",
                latitude=51.5,
                longitude=-0.12,
            )
        ],
        itinerary=[
            ItineraryDay(
                date="2026-12-16",
                title="Museums",
                activities=[
                    ItineraryActivity(
                        time="10:00",
                        end_time="12:00",
                        name="British Museum",
                        category="entertainment.museum",
                    )
                ],
            )
        ],
    )
    fake = FakeGraph(result={"final_plan": plan})
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips", json=request_payload())

    assert response.status_code == 200
    body = response.json()
    assert body["itinerary"][0]["activities"][0]["name"] == "British Museum"
    assert body["places"][0]["name"] == "British Museum"
    assert body["notes"] == ["The travel plan was sent via Telegram."]


def test_create_trip_invalid_payload(client: TestClient) -> None:
    response = client.post("/api/v1/trips", json={"origin": "Warsaw"})

    assert response.status_code == 422


def test_create_trip_rejects_inconsistent_dates(client: TestClient) -> None:
    payload = request_payload()
    payload["return_date"] = payload["departure_date"]

    response = client.post("/api/v1/trips", json=payload)

    assert response.status_code == 422


def test_create_trip_failure_returns_bad_gateway(client: TestClient) -> None:
    fake = FakeGraph(result={"final_plan": None, "status": "failed"})
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips", json=request_payload())

    assert response.status_code == 502
    assert response.json()["detail"] == PLANNING_FAILED_DETAIL


def test_create_trip_workflow_error_is_not_exposed(client: TestClient) -> None:
    fake = FakeGraph(error=RuntimeError("boom: internal-secret-key"))
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips", json=request_payload())

    assert response.status_code == 502
    assert response.json()["detail"] == PLANNING_FAILED_DETAIL
    assert "secret" not in response.text
    assert "boom" not in response.text


def test_create_trip_does_not_send_telegram(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    async def fake_notification(text: str, chat_id: str) -> None:
        calls.append(text)

    from travel_agent.graph import nodes

    monkeypatch.setattr(nodes, "send_plan_notification", fake_notification)

    request = TravelRequest.model_validate(request_payload())
    plan = TravelPlan(request=request, currency="EUR")
    fake = FakeGraph(result={"final_plan": plan})
    app.dependency_overrides[get_graph] = lambda: fake

    response = client.post("/api/v1/trips", json=request_payload())

    assert response.status_code == 200
    assert calls == []
