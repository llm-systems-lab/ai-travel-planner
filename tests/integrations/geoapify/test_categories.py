"""Tests for the Geoapify place category allowlist."""

from travel_agent.integrations.geoapify.categories import (
    AIRPORT_CATEGORY,
    ATTRACTION_CATEGORIES,
    MUSEUM_CATEGORY,
    RESTAURANT_CATEGORIES,
    SIGHTSEEING_CATEGORIES,
    SUPPORTED_CATEGORIES,
)


def test_supported_categories_are_fully_expanded() -> None:
    # Museums, historic sights and heritage are all discoverable.
    assert MUSEUM_CATEGORY in SUPPORTED_CATEGORIES
    assert "tourism.sights" in SUPPORTED_CATEGORIES
    assert "heritage" in SUPPORTED_CATEGORIES
    assert "entertainment.culture" in SUPPORTED_CATEGORIES
    assert "tourism.attraction" in SUPPORTED_CATEGORIES
    assert AIRPORT_CATEGORY in SUPPORTED_CATEGORIES


def test_supported_categories_do_not_overlap_parent_and_child() -> None:
    # A parent already matches its children; listing both would be a redundant,
    # overlapping filter, so no supported category may be a prefix of another.
    categories = sorted(SUPPORTED_CATEGORIES)
    for index, parent in enumerate(categories):
        for other in categories[index + 1 :]:
            assert not other.startswith(parent + "."), f"{parent} overlaps {other}"


def test_sightseeing_categories_exclude_catering_and_airports() -> None:
    assert AIRPORT_CATEGORY not in SIGHTSEEING_CATEGORIES
    for category in RESTAURANT_CATEGORIES:
        assert category not in SIGHTSEEING_CATEGORIES


def test_attraction_categories_only_contain_roots() -> None:
    for category in ATTRACTION_CATEGORIES:
        assert not any(
            category != other and category.startswith(other + ".")
            for other in SUPPORTED_CATEGORIES
        )


def test_supported_categories_include_restaurants() -> None:
    assert "catering.restaurant" in RESTAURANT_CATEGORIES
    assert set(RESTAURANT_CATEGORIES).issubset(SUPPORTED_CATEGORIES)
