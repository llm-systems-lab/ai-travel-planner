"""Unit tests for asyncpg/Neon DSN normalization (no network access)."""

import ssl

import pytest

from travel_agent.db.engine import create_database_engine, normalize_database_url

POOLED_NEON = (
    "postgresql://user:secret@ep-cool-pooler.eu-central-1.aws.neon.tech/neondb"
    "?sslmode=require&channel_binding=require"
)


def test_normalize_supports_neon_pooled_string() -> None:
    url, connect_args = normalize_database_url(POOLED_NEON)

    assert url.startswith("postgresql+asyncpg://")
    # libpq-only params are removed so asyncpg never receives unknown kwargs.
    assert "sslmode" not in url
    assert "channel_binding" not in url
    assert "prepared_statement_cache_size=0" in url
    assert "secret" in url  # rendered for server-side use only
    # SSL is configured for asyncpg as an SSLContext, not a query parameter.
    assert isinstance(connect_args["ssl"], ssl.SSLContext)
    # Statement caching is disabled for PgBouncer (Neon pooler) compatibility.
    assert connect_args["statement_cache_size"] == 0


def test_normalize_preserves_pooler_host_and_supported_params() -> None:
    url, _ = normalize_database_url(
        "postgresql://user:pw@ep-cool-pooler.eu-central-1.aws.neon.tech/neondb"
        "?sslmode=require&target_session_attrs=read-write&channel_binding=require"
    )

    assert "ep-cool-pooler.eu-central-1.aws.neon.tech" in url
    assert "/neondb" in url
    # asyncpg-supported params are preserved; only unsupported ones are dropped.
    assert "target_session_attrs=read-write" in url
    assert "channel_binding" not in url
    assert "sslmode" not in url


def test_normalize_enables_ssl_for_neon_without_sslmode() -> None:
    url, connect_args = normalize_database_url(
        "postgresql://user:pw@ep-x.aws.neon.tech/neondb"
    )

    assert url.startswith("postgresql+asyncpg://")
    assert isinstance(connect_args["ssl"], ssl.SSLContext)


def test_normalize_leaves_non_neon_without_ssl() -> None:
    _, connect_args = normalize_database_url(
        "postgresql://user:pw@localhost:5432/travel"
    )

    assert "ssl" not in connect_args
    assert connect_args["statement_cache_size"] == 0


@pytest.mark.parametrize("mode", ["disable"])
def test_normalize_respects_disabled_ssl(mode: str) -> None:
    _, connect_args = normalize_database_url(
        f"postgresql://user:pw@ep-x.aws.neon.tech/neondb?sslmode={mode}"
    )

    assert "ssl" not in connect_args


def test_normalize_keeps_asyncpg_driver() -> None:
    url, _ = normalize_database_url("postgresql+asyncpg://u:p@host/db")
    assert url.startswith("postgresql+asyncpg://")


def test_create_engine_uses_asyncpg() -> None:
    engine = create_database_engine("postgresql://user:pw@localhost/travel")
    try:
        assert engine.url.drivername == "postgresql+asyncpg"
    finally:
        # No connection is opened by construction; dispose is a no-op.
        import asyncio

        asyncio.run(engine.dispose())
