"""Tests for the travel planning REST API (graph mocked; no external calls)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from travel_agent.api.routes import (
    CITY_SUGGESTIONS_FAILED_DETAIL,
    PLACE_DETAILS_FAILED_DETAIL,
    PLANNING_FAILED_DETAIL,
    get_geoapify_client,
    get_graph,
)
from travel_agent.graph import graph as compiled_graph
from travel_agent.integrations.geoapify import GeoapifyError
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
def client(configured_access: Any, auth_headers: dict[str, str]) -> TestClient:
    test_client = TestClient(
        app,
        headers={**auth_headers, "X-Client-ID": "11111111-1111-1111-1111-111111111111"},
    )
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
    # The endpoint returns the saved trip record (id + plan); with no database
    # configured there is no persisted id.
    assert body["id"] is None
    assert body["plan"]["currency"] == "EUR"
    assert body["plan"]["request"]["origin"] == "Warsaw, Poland"
    assert body["plan"]["request"]["adults"] == 1
    assert body["plan"]["flight_options"] == []
    assert body["plan"]["itinerary"] == []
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
    assert body["plan"]["itinerary"][0]["activities"][0]["name"] == "British Museum"
    assert body["plan"]["places"][0]["name"] == "British Museum"
    assert body["plan"]["notes"] == ["The travel plan was sent via Telegram."]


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


class FakeGeoapifyClient:
    """Minimal stand-in for :class:`GeoapifyClient` for the places endpoints."""

    def __init__(
        self,
        data: dict[str, Any] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._data = data
        self._error = error
        self.calls: list[str] = []
        self.autocomplete_calls: list[tuple[str, int]] = []

    async def place_details(self, place_id: str) -> dict[str, Any]:
        self.calls.append(place_id)
        if self._error is not None:
            raise self._error
        assert self._data is not None
        return self._data

    async def autocomplete_cities(self, text: str, limit: int) -> dict[str, Any]:
        self.autocomplete_calls.append((text, limit))
        if self._error is not None:
            raise self._error
        assert self._data is not None
        return self._data

    async def aclose(self) -> None:  # pragma: no cover - nothing to close
        return None


def _place_details_payload() -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "place_id": "abc123",
                    "name": "British Museum",
                    "categories": ["entertainment.museum"],
                    "formatted": "Great Russell St, London",
                    "lat": 51.5194,
                    "lon": -0.127,
                },
            }
        ],
    }


def test_get_place_details_returns_available_fields_only(
    client: TestClient,
) -> None:
    fake = FakeGeoapifyClient(data=_place_details_payload())
    app.dependency_overrides[get_geoapify_client] = lambda: fake

    response = client.get("/api/v1/places/abc123")

    assert response.status_code == 200
    body = response.json()
    assert body["place_id"] == "abc123"
    assert body["name"] == "British Museum"
    assert body["category"] == "entertainment.museum"
    assert body["address"] == "Great Russell St, London"
    assert body["latitude"] == 51.5194
    assert body["longitude"] == -0.127
    # Fields Geoapify did not return are omitted, not null.
    assert "opening_hours" not in body
    assert "phone" not in body
    assert "website" not in body
    assert fake.calls == ["abc123"]


def test_get_place_details_not_found(client: TestClient) -> None:
    fake = FakeGeoapifyClient(data={"type": "FeatureCollection", "features": []})
    app.dependency_overrides[get_geoapify_client] = lambda: fake

    response = client.get("/api/v1/places/missing")

    assert response.status_code == 404


def test_get_place_details_provider_error_is_generic(client: TestClient) -> None:
    fake = FakeGeoapifyClient(error=GeoapifyError("boom: internal-secret"))
    app.dependency_overrides[get_geoapify_client] = lambda: fake

    response = client.get("/api/v1/places/abc123")

    assert response.status_code == 502
    assert response.json()["detail"] == PLACE_DETAILS_FAILED_DETAIL
    assert "secret" not in response.text
    assert "boom" not in response.text


def _city_payload() -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "place_id": "city-1",
                    "city": "Paris",
                    "country": "France",
                    "country_code": "fr",
                    "lat": 48.8566,
                    "lon": 2.3522,
                    "formatted": "Paris, France",
                    "state": "Île-de-France",
                },
            }
        ],
    }


def test_search_cities_returns_only_frontend_fields(client: TestClient) -> None:
    fake = FakeGeoapifyClient(data=_city_payload())
    app.dependency_overrides[get_geoapify_client] = lambda: fake

    response = client.get("/api/v1/places/cities", params={"text": "Par"})

    assert response.status_code == 200
    body = response.json()
    assert body == [
        {
            "name": "Paris",
            "country": "France",
            "country_code": "fr",
            "latitude": 48.8566,
            "longitude": 2.3522,
        }
    ]
    assert fake.autocomplete_calls == [("Par", 5)]


def test_search_cities_empty_results(client: TestClient) -> None:
    fake = FakeGeoapifyClient(data={"type": "FeatureCollection", "features": []})
    app.dependency_overrides[get_geoapify_client] = lambda: fake

    response = client.get("/api/v1/places/cities", params={"text": "Nowhere"})

    assert response.status_code == 200
    assert response.json() == []
    assert fake.autocomplete_calls == [("Nowhere", 5)]


def test_search_cities_forwards_limit(client: TestClient) -> None:
    fake = FakeGeoapifyClient(data=_city_payload())
    app.dependency_overrides[get_geoapify_client] = lambda: fake

    response = client.get("/api/v1/places/cities", params={"text": "Par", "limit": 3})

    assert response.status_code == 200
    assert fake.autocomplete_calls == [("Par", 3)]


def test_search_cities_short_query_skips_provider(client: TestClient) -> None:
    fake = FakeGeoapifyClient(data=_city_payload())
    app.dependency_overrides[get_geoapify_client] = lambda: fake

    response = client.get("/api/v1/places/cities", params={"text": "P"})

    assert response.status_code == 200
    assert response.json() == []
    assert fake.autocomplete_calls == []


def test_search_cities_blank_query_skips_provider(client: TestClient) -> None:
    fake = FakeGeoapifyClient(data=_city_payload())
    app.dependency_overrides[get_geoapify_client] = lambda: fake

    response = client.get("/api/v1/places/cities", params={"text": "   "})

    assert response.status_code == 200
    assert response.json() == []
    assert fake.autocomplete_calls == []


@pytest.mark.parametrize("limit", [0, -1, 6, 100])
def test_search_cities_limit_out_of_range_is_rejected(
    client: TestClient, limit: int
) -> None:
    fake = FakeGeoapifyClient(data=_city_payload())
    app.dependency_overrides[get_geoapify_client] = lambda: fake

    response = client.get(
        "/api/v1/places/cities", params={"text": "Paris", "limit": limit}
    )

    assert response.status_code == 422
    assert fake.autocomplete_calls == []


def test_search_cities_missing_text_is_rejected(client: TestClient) -> None:
    fake = FakeGeoapifyClient(data=_city_payload())
    app.dependency_overrides[get_geoapify_client] = lambda: fake

    response = client.get("/api/v1/places/cities")

    assert response.status_code == 422
    assert fake.autocomplete_calls == []


def test_search_cities_over_long_text_is_rejected(client: TestClient) -> None:
    fake = FakeGeoapifyClient(data=_city_payload())
    app.dependency_overrides[get_geoapify_client] = lambda: fake

    response = client.get("/api/v1/places/cities", params={"text": "x" * 257})

    assert response.status_code == 422
    assert fake.autocomplete_calls == []


def test_search_cities_provider_error_is_generic(client: TestClient) -> None:
    fake = FakeGeoapifyClient(error=GeoapifyError("boom: internal-secret"))
    app.dependency_overrides[get_geoapify_client] = lambda: fake

    response = client.get("/api/v1/places/cities", params={"text": "Paris"})

    assert response.status_code == 502
    assert response.json()["detail"] == CITY_SUGGESTIONS_FAILED_DETAIL
    assert "secret" not in response.text
    assert "boom" not in response.text


def test_search_cities_drops_unrelated_provider_matches(
    client: TestClient,
) -> None:
    fake = FakeGeoapifyClient(
        data={
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "place_id": "city-warsaw",
                        "city": "Warsaw",
                        "country": "Poland",
                        "country_code": "pl",
                        "lat": 52.23,
                        "lon": 21.01,
                    },
                },
                {
                    "type": "Feature",
                    "properties": {
                        "place_id": "city-varanasi",
                        "city": "Varanasi",
                        "country": "India",
                        "country_code": "in",
                        "lat": 25.32,
                        "lon": 82.97,
                    },
                },
            ],
        }
    )
    app.dependency_overrides[get_geoapify_client] = lambda: fake

    response = client.get("/api/v1/places/cities", params={"text": "war"})

    assert response.status_code == 200
    assert [city["name"] for city in response.json()] == ["Warsaw"]
