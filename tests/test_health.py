"""Tests for the FastAPI application and health-check access-log filtering."""

import logging

from fastapi.testclient import TestClient

from travel_agent.main import HEALTH_PATH, HealthCheckAccessFilter, app

client = TestClient(app)


def _access_record(path: str) -> logging.LogRecord:
    """Build a Uvicorn-shaped access LogRecord for ``path``."""
    return logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=(("127.0.0.1", 12345), "GET", path, "1.1", 200),
        exc_info=None,
    )


def test_health_returns_ok() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_filter_drops_health_requests() -> None:
    access_filter = HealthCheckAccessFilter()

    assert access_filter.filter(_access_record(HEALTH_PATH)) is False
    assert access_filter.filter(_access_record("/health?probe=1")) is False


def test_filter_keeps_other_requests() -> None:
    access_filter = HealthCheckAccessFilter()

    for path in ("/api/v1/trips", "/docs", "/openapi.json", "/healthz", "/"):
        assert access_filter.filter(_access_record(path)) is True


def test_filter_keeps_unexpected_record_shape() -> None:
    access_filter = HealthCheckAccessFilter()
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="unstructured message",
        args=None,
        exc_info=None,
    )

    assert access_filter.filter(record) is True


def test_filter_is_installed_on_uvicorn_access_logger() -> None:
    filters = logging.getLogger("uvicorn.access").filters

    assert any(isinstance(item, HealthCheckAccessFilter) for item in filters)
