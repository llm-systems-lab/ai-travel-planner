"""Async SQLAlchemy engine construction with Neon/asyncpg specifics.

The application is configured with a standard libpq DSN (``DATABASE_URL``),
including Neon's pooled connection string
(``postgresql://...?...sslmode=require``). This module normalizes that DSN to the
``asyncpg`` driver and translates the pieces asyncpg needs to be told explicitly:

- ``sslmode`` is not an asyncpg connection argument, so it is removed from the
  query string and turned into an ``ssl`` argument.
- Neon's pooler (PgBouncer) cannot use cached prepared statements, so both the
  asyncpg-level and SQLAlchemy-level statement caches are disabled.
"""

from __future__ import annotations

import ssl
from typing import Any

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

# Query parameters asyncpg rejects as unknown kwargs. Neon's pooler URL commonly
# carries ``channel_binding``. Other libpq parameters that asyncpg does accept
# (e.g. ``target_session_attrs``) are preserved rather than stripped.
_UNSUPPORTED_QUERY_PARAMS = ("channel_binding",)


def _ssl_for_mode(mode: str) -> ssl.SSLContext | None:
    """Translate a libpq ``sslmode`` value into an asyncpg ``ssl`` argument."""
    normalized = mode.strip().lower()
    if normalized in ("", "disable"):
        return None
    context = ssl.create_default_context()
    if normalized in ("allow", "prefer", "require"):
        # Encrypt without verifying the server certificate (libpq semantics).
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


def normalize_database_url(database_url: str) -> tuple[str, dict[str, Any]]:
    """Return an asyncpg DSN and the ``connect_args`` asyncpg needs.

    The returned URL is safe to render (the password is preserved, since it is
    only ever used server-side and never logged).
    """
    url = make_url(database_url)
    if url.drivername.startswith("postgres"):
        url = url.set(drivername="postgresql+asyncpg")

    query = dict(url.query)
    sslmode = query.pop("sslmode", None)
    for param in _UNSUPPORTED_QUERY_PARAMS:
        query.pop(param, None)
    # Disable SQLAlchemy's asyncpg prepared-statement cache via the documented
    # URL parameter; the asyncpg-level cache is disabled below in connect_args.
    query["prepared_statement_cache_size"] = "0"
    url = url.set(query=query)

    connect_args: dict[str, Any] = {}
    if sslmode is not None:
        ssl_context = _ssl_for_mode(sslmode)
    elif "neon.tech" in (url.host or ""):
        # Neon requires TLS even when the DSN omits sslmode.
        ssl_context = _ssl_for_mode("require")
    else:
        ssl_context = None
    if ssl_context is not None:
        connect_args["ssl"] = ssl_context

    # PgBouncer (Neon pooler) does not support cached prepared statements.
    connect_args["statement_cache_size"] = 0

    return url.render_as_string(hide_password=False), connect_args


def create_database_engine(database_url: str) -> AsyncEngine:
    """Build an async engine for the given libpq DSN."""
    normalized_url, connect_args = normalize_database_url(database_url)
    return create_async_engine(
        normalized_url,
        connect_args=connect_args,
        pool_pre_ping=True,
    )
