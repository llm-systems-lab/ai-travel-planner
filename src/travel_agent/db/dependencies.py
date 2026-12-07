"""FastAPI dependencies for trip persistence."""

from __future__ import annotations

from travel_agent.config import get_settings
from travel_agent.db.repository import TripRepository
from travel_agent.db.session import get_session_factory

TRIP_HISTORY_UNAVAILABLE_DETAIL = "Trip history is unavailable."


def get_trip_repository() -> TripRepository | None:
    """Return a trip repository when ``DATABASE_URL`` is configured, else ``None``.

    Exposed as a FastAPI dependency so tests can override it without a database,
    and so trip planning keeps working when persistence is not configured.
    """
    if not get_settings().database_url:
        return None
    return TripRepository(get_session_factory())
