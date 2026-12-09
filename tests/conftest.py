"""Shared pytest configuration.

Classifies every test run in LangSmith with ``run_type="pytest"`` so traces from
the test suite are distinguishable from production and smoke runs.
"""

from collections.abc import Iterator

import pytest

from travel_agent.config import Settings
from travel_agent.tracing import RUN_TYPE_ENV

TEST_ACCESS_PASSWORD = "test-access-password"
TEST_ACCESS_TOKEN_SECRET = "test-access-token-secret-0123456789abcdef"


def access_settings() -> Settings:
    """Return configured settings for the access-controlled API tests."""
    return Settings(
        _env_file=None,
        app_access_password=TEST_ACCESS_PASSWORD,
        app_access_token_secret=TEST_ACCESS_TOKEN_SECRET,
    )


@pytest.fixture
def access_control_settings() -> Settings:
    """The settings the app uses to validate passwords and tokens."""
    return access_settings()


@pytest.fixture
def configured_access(access_control_settings: Settings) -> Iterator[Settings]:
    """Point the app at known access credentials for the duration of a test."""
    from travel_agent.api import auth
    from travel_agent.main import app

    app.dependency_overrides[auth.get_access_settings] = lambda: access_control_settings
    yield access_control_settings
    app.dependency_overrides.pop(auth.get_access_settings, None)


@pytest.fixture
def auth_headers(access_control_settings: Settings) -> dict[str, str]:
    """A valid ``Authorization`` header for protected endpoints."""
    from travel_agent.api.auth import create_access_token

    token = create_access_token(access_control_settings)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _classify_langsmith_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(RUN_TYPE_ENV, "pytest")


@pytest.fixture(autouse=True)
def _disable_selection_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests offline: the Selection Agent is unavailable unless overridden.

    Tests that exercise the Selection Agent replace ``create_selection_agent``
    with their own fake, which takes precedence over this default.
    """
    from travel_agent.graph import nodes

    async def _unavailable() -> None:
        raise RuntimeError("Selection Agent disabled in tests.")

    monkeypatch.setattr(nodes, "create_selection_agent", _unavailable)


@pytest.fixture(autouse=True)
def _disable_trip_repository() -> Iterator[None]:
    """Keep tests offline: no database unless a test overrides the repository.

    Tests that exercise persistence replace ``get_trip_repository`` with a
    repository backed by an in-memory database, which takes precedence.
    """
    from travel_agent.db.dependencies import get_trip_repository
    from travel_agent.main import app

    app.dependency_overrides[get_trip_repository] = lambda: None
    yield
    app.dependency_overrides.pop(get_trip_repository, None)


@pytest.fixture(autouse=True)
def _fresh_generation_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give every test an isolated, empty generation rate limiter.

    Keeps the process-wide limiter from carrying attempts between tests, so a
    test that makes several ``/trips`` calls never inherits another test's quota.
    """
    from travel_agent.api import rate_limit

    monkeypatch.setattr(rate_limit, "generation_limiter", rate_limit.RateLimiter())
