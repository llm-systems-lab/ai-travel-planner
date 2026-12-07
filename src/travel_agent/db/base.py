"""Declarative base shared by the persistence models."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all ORM models (Alembic target metadata)."""
