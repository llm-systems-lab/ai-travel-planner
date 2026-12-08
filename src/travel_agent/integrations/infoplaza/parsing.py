"""Parsing helpers for Infoplaza forecast payloads.

Infoplaza returns its daily forecast as a list of per-day objects, with each
day carrying a Unix ``time`` timestamp in UTC. These helpers convert those
timestamps to the destination-local date using the response ``timezone`` and
expose the icon code that describes the day.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Daily fields consumed by the MCP server pruning and by ``weather.py``.
DAILY_FIELDS = (
    "time",
    "icon",
    "iconExtended",
    "temperatureHigh",
    "temperatureLow",
    "precipProbability",
    "precipIntensity",
    "windSpeed",
)


def epoch_to_local_date(timestamp: object, timezone: str) -> date | None:
    """Return the local date for a Unix timestamp in an IANA timezone.

    Infoplaza expresses each day as a UTC Unix timestamp (local midnight in the
    destination timezone), so it must be converted with ``zoneinfo`` rather than
    read as a naive date. Returns ``None`` for a non-numeric timestamp or an
    unknown or invalid timezone.
    """
    if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
        return None
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return None
    try:
        moment = datetime.fromtimestamp(timestamp, UTC)
    except (OverflowError, OSError, ValueError):
        return None
    return moment.astimezone(zone).date()


def icon_code(entry: Any) -> str | None:
    """Return the provider's raw icon identifier for a day, or ``None``.

    The extended icon code (``iconExtended``) is preferred over the basic
    ``icon``; the value is passed through exactly as returned by the provider and
    must never be presented as a human-readable weather description.
    """
    if not isinstance(entry, dict):
        return None
    for key in ("iconExtended", "icon"):
        value = entry.get(key)
        if isinstance(value, str) and value:
            return value
    return None
