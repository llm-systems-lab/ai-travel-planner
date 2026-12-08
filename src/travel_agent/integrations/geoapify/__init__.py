"""Geoapify integration for the Travel Planning Agent."""

from travel_agent.integrations.geoapify.categories import (
    AIRPORT_CATEGORY,
    ATTRACTION_CATEGORIES,
    CULTURE_CATEGORY,
    MUSEUM_CATEGORY,
    RESTAURANT_CATEGORIES,
    SIGHTSEEING_CATEGORIES,
    SUPPORTED_CATEGORIES,
)
from travel_agent.integrations.geoapify.client import (
    MAX_AUTOCOMPLETE_LIMIT,
    MAX_PLACES_LIMIT,
    MIN_AUTOCOMPLETE_LIMIT,
    MIN_PLACES_LIMIT,
    GeoapifyClient,
    GeoapifyError,
)

__all__ = [
    "AIRPORT_CATEGORY",
    "ATTRACTION_CATEGORIES",
    "CULTURE_CATEGORY",
    "MAX_AUTOCOMPLETE_LIMIT",
    "MAX_PLACES_LIMIT",
    "MIN_AUTOCOMPLETE_LIMIT",
    "MIN_PLACES_LIMIT",
    "MUSEUM_CATEGORY",
    "RESTAURANT_CATEGORIES",
    "SIGHTSEEING_CATEGORIES",
    "SUPPORTED_CATEGORIES",
    "GeoapifyClient",
    "GeoapifyError",
]
