"""Tests for shared-password access control and access-token verification."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient

from travel_agent.api.auth import (
    ACCESS_TOKEN_ALGORITHM,
    ACCESS_TOKEN_ISSUER,
    ACCESS_TOKEN_SUBJECT,
    ACCESS_TOKEN_TTL_SECONDS,
    INVALID_PASSWORD_DETAIL,
    INVALID_TOKEN_DETAIL,
    create_access_token,
    decode_access_token,
    get_access_settings,
    verify_password,
)
from travel_agent.config import Settings
from travel_agent.main import app


@pytest.fixture
def client(configured_access: Settings) -> Iterator[TestClient]:
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- password exchange -------------------------------------------------------


def test_valid_password_returns_a_signed_token(
    client: TestClient, access_control_settings: Settings
) -> None:
    response = client.post(
        "/api/v1/auth/access",
        json={"password": access_control_settings.app_access_password},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == ACCESS_TOKEN_TTL_SECONDS
    decoded = decode_access_token(body["access_token"], access_control_settings)
    assert decoded["sub"] == ACCESS_TOKEN_SUBJECT
    assert decoded["iss"] == ACCESS_TOKEN_ISSUER
    assert decoded["exp"] - decoded["iat"] == ACCESS_TOKEN_TTL_SECONDS


def test_invalid_password_is_rejected(
    client: TestClient, access_control_settings: Settings
) -> None:
    response = client.post("/api/v1/auth/access", json={"password": "not-the-password"})

    assert response.status_code == 401
    assert response.json()["detail"] == INVALID_PASSWORD_DETAIL
    assert response.headers["www-authenticate"] == "Bearer"


def test_empty_password_is_rejected(client: TestClient) -> None:
    response = client.post("/api/v1/auth/access", json={"password": ""})

    assert response.status_code == 401
    assert response.json()["detail"] == INVALID_PASSWORD_DETAIL


def test_missing_password_field_is_a_validation_error(client: TestClient) -> None:
    response = client.post("/api/v1/auth/access", json={})

    assert response.status_code == 422


def test_access_endpoint_is_public(client: TestClient) -> None:
    # No Authorization header is required to reach the password exchange.
    response = client.post("/api/v1/auth/access", json={"password": "wrong"})

    assert response.status_code == 401
    assert response.json()["detail"] == INVALID_PASSWORD_DETAIL


def _unconfigured_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Settings with no access credentials, independent of the developer's .env."""
    monkeypatch.delenv("APP_ACCESS_PASSWORD", raising=False)
    monkeypatch.delenv("APP_ACCESS_TOKEN_SECRET", raising=False)
    return Settings(_env_file=None)


def test_access_endpoint_reports_missing_configuration(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _unconfigured_settings(monkeypatch)
    app.dependency_overrides[get_access_settings] = lambda: settings

    response = client.post("/api/v1/auth/access", json={"password": "whatever"})

    assert response.status_code == 500


def test_verify_password_constant_time_comparison(
    access_control_settings: Settings,
) -> None:
    assert verify_password(
        access_control_settings.app_access_password, access_control_settings
    )
    assert not verify_password("not-the-password", access_control_settings)


# --- protected endpoints -----------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/api/v1/trips"),
        ("post", "/api/v1/trips/stream"),
        ("get", "/api/v1/places/cities"),
        ("get", "/api/v1/places/abc123"),
    ],
)
def test_protected_endpoints_require_a_token(
    client: TestClient, method: str, path: str
) -> None:
    response = getattr(client, method)(path)

    assert response.status_code == 401
    assert response.json()["detail"] == INVALID_TOKEN_DETAIL
    assert response.headers["www-authenticate"] == "Bearer"


def test_valid_token_is_accepted(
    client: TestClient, access_control_settings: Settings
) -> None:
    token = create_access_token(access_control_settings)

    # An empty body is a validation error only if the token was accepted.
    response = client.post("/api/v1/trips", json={}, headers=_bearer(token))

    assert response.status_code == 422


def test_expired_token_is_rejected(
    client: TestClient, access_control_settings: Settings
) -> None:
    expired = create_access_token(
        access_control_settings,
        now=datetime.now(UTC) - timedelta(seconds=ACCESS_TOKEN_TTL_SECONDS + 60),
    )

    response = client.get("/api/v1/places/cities", headers=_bearer(expired))

    assert response.status_code == 401
    assert response.json()["detail"] == INVALID_TOKEN_DETAIL


def test_token_with_invalid_signature_is_rejected(
    client: TestClient, access_control_settings: Settings
) -> None:
    now = int(datetime.now(UTC).timestamp())
    forged = jwt.encode(
        {
            "sub": ACCESS_TOKEN_SUBJECT,
            "iss": ACCESS_TOKEN_ISSUER,
            "iat": now,
            "exp": now + ACCESS_TOKEN_TTL_SECONDS,
        },
        "a-different-secret-that-is-long-enough-for-hs256",
        algorithm=ACCESS_TOKEN_ALGORITHM,
    )

    response = client.get("/api/v1/places/cities", headers=_bearer(forged))

    assert response.status_code == 401
    assert response.json()["detail"] == INVALID_TOKEN_DETAIL


def test_malformed_token_is_rejected(client: TestClient) -> None:
    response = client.get("/api/v1/places/cities", headers=_bearer("not-a-jwt"))

    assert response.status_code == 401
    assert response.json()["detail"] == INVALID_TOKEN_DETAIL


def test_non_bearer_scheme_is_rejected(client: TestClient) -> None:
    response = client.get(
        "/api/v1/places/cities", headers={"Authorization": "Basic abc123"}
    )

    assert response.status_code == 401
    assert response.json()["detail"] == INVALID_TOKEN_DETAIL


def test_token_signed_when_unconfigured_reports_server_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _unconfigured_settings(monkeypatch)
    app.dependency_overrides[get_access_settings] = lambda: settings

    response = client.get("/api/v1/places/cities", headers=_bearer("any-token-value"))

    assert response.status_code == 500


# --- public endpoints --------------------------------------------------------


def test_health_is_public(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
