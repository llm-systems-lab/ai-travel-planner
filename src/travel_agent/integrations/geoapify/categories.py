"""Supported Geoapify place categories.

Single source of truth for the categories the application is allowed to query.
The Destination Agent can only request these, so an LLM cannot send an
unsupported category (which Geoapify rejects with HTTP 400).
"""

MUSEUM_CATEGORY = "entertainment.museum"
ATTRACTION_CATEGORIES = ("tourism.attraction",)
RESTAURANT_CATEGORIES = ("catering.restaurant",)
AIRPORT_CATEGORY = "airport.international"

SUPPORTED_CATEGORIES = frozenset(
    (*ATTRACTION_CATEGORIES, *RESTAURANT_CATEGORIES, MUSEUM_CATEGORY, AIRPORT_CATEGORY)
)
