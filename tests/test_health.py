"""Tests for the FastAPI application."""

from fastapi.testclient import TestClient

from travel_agent.main import app

client = TestClient(app)


def test_health_returns_ok() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
