"""Geoapify integration for the Travel Planning Agent."""

from travel_agent.integrations.geoapify.categories import (
    ATTRACTION_CATEGORIES,
    MUSEUM_CATEGORY,
    RESTAURANT_CATEGORIES,
    SUPPORTED_CATEGORIES,
)
from travel_agent.integrations.geoapify.client import GeoapifyClient, GeoapifyError

__all__ = [
    "ATTRACTION_CATEGORIES",
    "MUSEUM_CATEGORY",
    "RESTAURANT_CATEGORIES",
    "SUPPORTED_CATEGORIES",
    "GeoapifyClient",
    "GeoapifyError",
]
