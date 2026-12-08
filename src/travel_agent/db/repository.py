"""Data-access layer for persisted trips."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from travel_agent.db.models import Trip


class TripRepository:
    """Stores and retrieves trips, always scoped to a client.

    Each method opens (and closes) its own session from the shared factory, so a
    repository instance is cheap and safe to create per request.
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def create(
        self,
        *,
        client_id: uuid.UUID,
        origin: str,
        destination: str,
        departure_date: date,
        return_date: date,
        plan: dict[str, Any],
    ) -> Trip:
        """Persist a generated plan and return the stored trip."""
        trip = Trip(
            client_id=client_id,
            origin=origin,
            destination=destination,
            departure_date=departure_date,
            return_date=return_date,
            plan=plan,
        )
        async with self._session_factory() as session:
            session.add(trip)
            await session.commit()
            await session.refresh(trip)
        return trip

    async def list_for_client(self, client_id: uuid.UUID) -> list[Trip]:
        """Return the client's trips, newest first."""
        async with self._session_factory() as session:
            result = await session.execute(
                select(Trip)
                .where(Trip.client_id == client_id)
                .order_by(Trip.created_at.desc(), Trip.id.desc())
            )
            return list(result.scalars().all())

    async def get_for_client(
        self, trip_id: uuid.UUID, client_id: uuid.UUID
    ) -> Trip | None:
        """Return the trip only when it belongs to the client."""
        async with self._session_factory() as session:
            result = await session.execute(
                select(Trip).where(Trip.id == trip_id, Trip.client_id == client_id)
            )
            return result.scalar_one_or_none()

    async def update_plan_for_client(
        self,
        trip_id: uuid.UUID,
        client_id: uuid.UUID,
        plan: dict[str, Any],
    ) -> Trip | None:
        """Replace the client's trip plan; return the trip or ``None`` if absent."""
        async with self._session_factory() as session:
            result = await session.execute(
                select(Trip).where(Trip.id == trip_id, Trip.client_id == client_id)
            )
            trip = result.scalar_one_or_none()
            if trip is None:
                return None
            trip.plan = plan
            await session.commit()
            await session.refresh(trip)
            return trip

    async def delete_for_client(self, trip_id: uuid.UUID, client_id: uuid.UUID) -> bool:
        """Delete the client's trip; return whether a row was removed."""
        async with self._session_factory() as session:
            trip = await session.get(Trip, trip_id)
            if trip is None or trip.client_id != client_id:
                return False
            await session.delete(trip)
            await session.commit()
            return True
