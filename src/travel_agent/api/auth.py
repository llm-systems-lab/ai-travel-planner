"""Shared-password access control for the REST API.

A single server-configured password unlocks the API. Clients exchange it at
``POST /api/v1/auth/access`` for a short-lived signed JWT (24 hours) and then
send that token as ``Authorization: Bearer <token>`` on every protected request.

The scheme is stateless: no users, sessions, or database are involved — only the
configured password and signing secret (never hardcoded).
"""

from __future__ import annotations

import hmac
from datetime import UTC, datetime
from typing import Annotated, Any

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from travel_agent.config import Settings, get_settings

ACCESS_TOKEN_ALGORITHM = "HS256"
ACCESS_TOKEN_TTL_SECONDS = 24 * 60 * 60
ACCESS_TOKEN_ISSUER = "ai-travel-planner"
ACCESS_TOKEN_SUBJECT = "api-access"
BEARER_SCHEME = "Bearer"

INVALID_PASSWORD_DETAIL = "Invalid access password."
INVALID_TOKEN_DETAIL = "Invalid or missing access token."
ACCESS_NOT_CONFIGURED_DETAIL = "Access control is not configured."

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

_bearer = HTTPBearer(auto_error=False)


class AccessTokenRequest(BaseModel):
    """Credentials exchanged for an access token."""

    password: str


class AccessTokenResponse(BaseModel):
    """A signed access token and its metadata."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int


def get_access_settings() -> Settings:
    """Return the settings holding the shared password and signing secret.

    Exposed as a FastAPI dependency so tests can override it without touching
    the process environment.
    """
    return get_settings()


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": BEARER_SCHEME},
    )


def _required_setting(value: str | None) -> str:
    if not value:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=ACCESS_NOT_CONFIGURED_DETAIL,
        )
    return value


def verify_password(provided: str, settings: Settings) -> bool:
    """Return whether ``provided`` matches the configured password.

    Uses a constant-time comparison so response timing does not reveal how many
    leading characters matched.
    """
    expected = _required_setting(settings.app_access_password).encode("utf-8")
    return hmac.compare_digest(provided.encode("utf-8"), expected)


def create_access_token(settings: Settings, *, now: datetime | None = None) -> str:
    """Return a signed access token valid for ``ACCESS_TOKEN_TTL_SECONDS``.

    ``now`` is injectable so tests can mint already-expired tokens.
    """
    issued_at = now or datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": ACCESS_TOKEN_SUBJECT,
        "iss": ACCESS_TOKEN_ISSUER,
        "iat": int(issued_at.timestamp()),
        "exp": int(issued_at.timestamp()) + ACCESS_TOKEN_TTL_SECONDS,
    }
    return jwt.encode(
        payload,
        _required_setting(settings.app_access_token_secret),
        algorithm=ACCESS_TOKEN_ALGORITHM,
    )


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """Decode and verify ``token``, raising ``401`` when it is not valid."""
    try:
        return jwt.decode(
            token,
            _required_setting(settings.app_access_token_secret),
            algorithms=[ACCESS_TOKEN_ALGORITHM],
            issuer=ACCESS_TOKEN_ISSUER,
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.PyJWTError:
        raise _unauthorized(INVALID_TOKEN_DETAIL) from None


def require_access_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: Annotated[Settings, Depends(get_access_settings)],
) -> None:
    """FastAPI dependency enforcing a valid ``Authorization: Bearer`` token."""
    if credentials is None:
        raise _unauthorized(INVALID_TOKEN_DETAIL)
    decode_access_token(credentials.credentials, settings)


@router.post("/access", response_model=AccessTokenResponse)
async def create_access(
    request: AccessTokenRequest,
    settings: Annotated[Settings, Depends(get_access_settings)],
) -> AccessTokenResponse:
    """Exchange the shared password for a signed, short-lived access token."""
    if not verify_password(request.password, settings):
        raise _unauthorized(INVALID_PASSWORD_DETAIL)
    token = create_access_token(settings)
    return AccessTokenResponse(access_token=token, expires_in=ACCESS_TOKEN_TTL_SECONDS)
