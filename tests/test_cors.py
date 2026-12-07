"""CORS configuration tests for the FastAPI application."""

from fastapi.testclient import TestClient

from travel_agent.config import get_settings
from travel_agent.main import app

client = TestClient(app)

_PREFLIGHT_HEADERS = {
    "Access-Control-Request-Method": "POST",
    "Access-Control-Request-Headers": "content-type",
}


def _configured_origins() -> list[str]:
    raw = get_settings().cors_allow_origins
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def test_cors_preflight_allows_a_configured_origin() -> None:
    origin = _configured_origins()[0]

    response = client.options(
        "/api/v1/trips", headers={"Origin": origin, **_PREFLIGHT_HEADERS}
    )

    assert response.status_code in (200, 204)
    assert response.headers["access-control-allow-origin"] == origin
    assert "POST" in response.headers["access-control-allow-methods"]
    assert "content-type" in response.headers["access-control-allow-headers"].lower()


def test_cors_does_not_allow_unconfigured_origin() -> None:
    response = client.options(
        "/api/v1/trips",
        headers={"Origin": "https://not-allowed.example.com", **_PREFLIGHT_HEADERS},
    )

    assert "access-control-allow-origin" not in response.headers


def test_cors_preflight_allows_the_stream_endpoint() -> None:
    origin = _configured_origins()[0]

    response = client.options(
        "/api/v1/trips/stream", headers={"Origin": origin, **_PREFLIGHT_HEADERS}
    )

    assert response.status_code in (200, 204)
    assert response.headers["access-control-allow-origin"] == origin


def test_cors_preflight_allows_the_authorization_header() -> None:
    origin = _configured_origins()[0]

    response = client.options(
        "/api/v1/trips",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )

    assert response.status_code in (200, 204)
    allowed = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed
    assert "content-type" in allowed
