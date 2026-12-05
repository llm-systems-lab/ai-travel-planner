"""Supported Geoapify place categories.

Single source of truth for the categories the application is allowed to query.
The Destination Agent can only request these, so an LLM cannot send an
unsupported category (which Geoapify rejects with HTTP 400).

Only *root* categories are listed for a hierarchy: a parent category already
matches all of its children, so pairing a parent with one of its own children
(for example ``tourism.attraction`` with ``tourism.attraction.artwork``) would be
an overlapping, redundant filter. The parents below are therefore disjoint.
"""

# Museums and other cultural venues.
MUSEUM_CATEGORY = "entertainment.museum"
# ``entertainment.culture`` covers galleries, arts centres and theatres.
CULTURE_CATEGORY = "entertainment.culture"

# Tourist attractions and historic sights. Parents only:
# - ``tourism.attraction`` covers artworks, fountains and viewpoints;
# - ``tourism.sights`` covers castles, forts, memorials, monasteries, ruins,
#   towers and places of worship;
# - ``heritage`` covers heritage sites such as UNESCO sites.
ATTRACTION_CATEGORIES = (
    "tourism.attraction",
    "tourism.sights",
    "heritage",
)

RESTAURANT_CATEGORIES = (
    "catering.restaurant",
    "catering.cafe",
)

AIRPORT_CATEGORY = "airport.international"

# Visitor attractions: everything that is not catering and not an airport. Used
# to keep sightseeing searches separate from restaurant searches.
SIGHTSEEING_CATEGORIES = (
    *ATTRACTION_CATEGORIES,
    MUSEUM_CATEGORY,
    CULTURE_CATEGORY,
)

SUPPORTED_CATEGORIES = frozenset(
    (*SIGHTSEEING_CATEGORIES, *RESTAURANT_CATEGORIES, AIRPORT_CATEGORY)
)
