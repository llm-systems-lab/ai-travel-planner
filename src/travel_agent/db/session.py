"""Async session factory for the application database."""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from travel_agent.config import get_settings
from travel_agent.db.engine import create_database_engine


@lru_cache
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the process-wide async session factory.

    Built lazily so importing the app never opens a database connection and so
    ``DATABASE_URL`` is only required when persistence is actually used.
    """
    database_url = get_settings().database_url
    if not database_url:
        raise RuntimeError("DATABASE_URL is not configured.")
    engine = create_database_engine(database_url)
    return async_sessionmaker(engine, expire_on_commit=False)
