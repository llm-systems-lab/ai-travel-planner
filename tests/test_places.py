"""Tests for deterministic Geoapify place extraction (no network calls)."""

import json
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

from travel_agent.places import (
    MAX_PLACE_TARGET,
    MIN_PLACE_TARGET,
    PLACES_PER_DAY,
    STATUS_FAILED,
    STATUS_INVALID,
    STATUS_NOT_CALLED,
    STATUS_VALID,
    allows_llm_fallback,
    city_suggestions_from_response,
    extract_places,
    merge_places,
    normalize_name,
    place_details_from_response,
    place_status_note,
    places_from_tool_messages,
    target_place_count,
)
from travel_agent.schemas import Place


def _ai_call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def _tool(name: str, payload: Any, call_id: str) -> ToolMessage:
    return ToolMessage(content=json.dumps(payload), tool_call_id=call_id, name=name)


def _feature(
    name: Any,
    *,
    lat: Any = 51.5,
    lon: Any = -0.1,
    categories: Any = None,
    place_id: Any = None,
) -> dict[str, Any]:
    properties: dict[str, Any] = {
        "name": name,
        "lat": lat,
        "lon": lon,
        "categories": list(categories or []),
    }
    if place_id is not None:
        properties["place_id"] = place_id
    return {"type": "Feature", "properties": properties}


def _collection(*features: Any) -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": list(features)}


def test_museum_search_assigns_museum_category() -> None:
    messages = [
        _ai_call(
            "search_places",
            {"categories": ["entertainment.museum"], "radius": 1000},
            "c1",
        ),
        _tool(
            "search_places",
            _collection(
                _feature(
                    "Kirkaldy Testing Museum",
                    categories=["entertainment.museum"],
                    place_id="p1",
                )
            ),
            "c1",
        ),
    ]

    places = places_from_tool_messages(messages)

    assert len(places) == 1
    assert places[0].category == "entertainment.museum"
    assert places[0].source_categories == ["entertainment.museum"]


def test_museum_beats_restaurant_regardless_of_search_tool() -> None:
    both = _collection(
        _feature(
            "Dual Museum",
            categories=["entertainment.museum", "catering.restaurant"],
            place_id="p1",
        )
    )
    searches = [
        ("search_places", {}),
        ("search_places", {}),
        ("search_places", {"categories": ["entertainment.museum"]}),
        ("search_places", {"categories": ["catering.restaurant"]}),
    ]

    for tool_name, args in searches:
        messages = [_ai_call(tool_name, args, "c1"), _tool(tool_name, both, "c1")]
        assert places_from_tool_messages(messages)[0].category == (
            "entertainment.museum"
        )


def test_attraction_beats_restaurant_when_both_present() -> None:
    feature = _collection(
        _feature(
            "Riverside Bistro and Landmark",
            categories=["catering.restaurant", "tourism.attraction"],
            place_id="p1",
        )
    )
    messages = [
        _ai_call("search_places", {"categories": ["catering.restaurant"]}, "c1"),
        _tool("search_places", feature, "c1"),
    ]

    assert places_from_tool_messages(messages)[0].category == "tourism.attraction"


def test_historic_sight_beats_restaurant_when_both_present() -> None:
    feature = _collection(
        _feature(
            "Castle Cafe",
            categories=["catering.restaurant", "tourism.sights.castle"],
            place_id="p1",
        )
    )
    messages = [
        _ai_call("search_places", {"categories": ["tourism.sights"]}, "c1"),
        _tool("search_places", feature, "c1"),
    ]

    assert places_from_tool_messages(messages)[0].category == "tourism.sights.castle"


def test_heritage_beats_restaurant_when_both_present() -> None:
    feature = _collection(
        _feature(
            "UNESCO Site Bistro",
            categories=["catering.restaurant", "heritage.unesco"],
            place_id="p1",
        )
    )
    messages = [
        _ai_call("search_places", {"categories": ["heritage"]}, "c1"),
        _tool("search_places", feature, "c1"),
    ]

    assert places_from_tool_messages(messages)[0].category == "heritage.unesco"


def test_culture_beats_restaurant_when_both_present() -> None:
    feature = _collection(
        _feature(
            "Gallery Cafe",
            categories=["catering.restaurant", "entertainment.culture.gallery"],
            place_id="p1",
        )
    )
    messages = [
        _ai_call("search_places", {"categories": ["entertainment.culture"]}, "c1"),
        _tool("search_places", feature, "c1"),
    ]

    assert places_from_tool_messages(messages)[0].category == (
        "entertainment.culture.gallery"
    )


def test_target_place_count_scales_with_trip_duration() -> None:
    assert target_place_count(1) == MIN_PLACE_TARGET
    assert target_place_count(3) == MIN_PLACE_TARGET
    assert target_place_count(8) == 8 * PLACES_PER_DAY
    assert target_place_count(90) == MAX_PLACE_TARGET
    # Non-positive durations are treated as a single day, never a negative count.
    assert target_place_count(0) == MIN_PLACE_TARGET


def test_category_is_consistent_across_search_tools() -> None:
    feature = _collection(
        _feature(
            "Dual Museum",
            categories=["catering.restaurant", "entertainment.museum"],
            place_id="p1",
        )
    )
    searches = [
        ("search_places", {}),
        ("search_places", {}),
        ("search_places", {"categories": ["catering.restaurant"]}),
    ]

    categories = {
        places_from_tool_messages(
            [_ai_call(tool_name, args, "c1"), _tool(tool_name, feature, "c1")]
        )[0].category
        for tool_name, args in searches
    }

    assert categories == {"entertainment.museum"}


def test_requested_category_absent_from_payload_is_never_assigned() -> None:
    messages = [
        _ai_call("search_places", {}, "c1"),
        _tool(
            "search_places",
            _collection(
                _feature(
                    "Kirkaldy Testing Museum",
                    categories=["entertainment.museum"],
                    place_id="p1",
                )
            ),
            "c1",
        ),
    ]

    places = places_from_tool_messages(messages)

    assert places[0].category == "entertainment.museum"
    assert places[0].category != "catering.restaurant"


def test_restaurant_feature_gets_restaurant_category() -> None:
    messages = [
        _ai_call("search_places", {}, "c1"),
        _tool(
            "search_places",
            _collection(
                _feature("Lemonia", categories=["catering.restaurant"], place_id="r1")
            ),
            "c1",
        ),
    ]

    places = places_from_tool_messages(messages)

    assert places[0].category == "catering.restaurant"


def test_unsupported_raw_category_is_preserved_as_fallback() -> None:
    messages = [
        _ai_call("search_places", {}, "c1"),
        _tool(
            "search_places",
            _collection(
                _feature(
                    "Sculpture",
                    categories=["tourism.attraction.artwork"],
                    place_id="a1",
                )
            ),
            "c1",
        ),
    ]

    places = places_from_tool_messages(messages)

    assert places[0].category == "tourism.attraction.artwork"
    assert places[0].source_categories == ["tourism.attraction.artwork"]


def test_missing_coordinates_are_skipped() -> None:
    messages = [
        _ai_call("search_places", {}, "c1"),
        _tool(
            "search_places",
            _collection(
                _feature("No Coords", lat=None, categories=["tourism.attraction"])
            ),
            "c1",
        ),
    ]

    assert places_from_tool_messages(messages) == []


def test_malformed_features_are_skipped() -> None:
    messages = [
        _ai_call("search_places", {}, "c1"),
        _tool(
            "search_places",
            {
                "features": [
                    "not-a-dict",
                    {"properties": None},
                    _feature(None, categories=["tourism.attraction"]),
                    _feature("", categories=["tourism.attraction"]),
                    _feature("No Category", categories=[]),
                ]
            },
            "c1",
        ),
    ]

    assert places_from_tool_messages(messages) == []


def test_duplicate_places_are_deduplicated_by_place_id() -> None:
    feature = _feature(
        "Tower of London", categories=["tourism.attraction"], place_id="p1"
    )
    messages = [
        _ai_call("search_places", {}, "c1"),
        _tool("search_places", _collection(feature), "c1"),
        _ai_call("search_places", {"categories": ["entertainment.museum"]}, "c2"),
        _tool("search_places", _collection(feature), "c2"),
    ]

    places = places_from_tool_messages(messages)

    assert len(places) == 1


def test_duplicate_places_are_deduplicated_without_place_id() -> None:
    feature = _feature("Tower of London", categories=["tourism.attraction"])
    messages = [
        _ai_call("search_places", {}, "c1"),
        _tool("search_places", _collection(feature), "c1"),
        _ai_call("search_places", {"categories": ["entertainment.museum"]}, "c2"),
        _tool("search_places", _collection(feature), "c2"),
    ]

    places = places_from_tool_messages(messages)

    assert len(places) == 1


def test_non_place_tool_features_are_ignored() -> None:
    feature = _feature("Paris", categories=["tourism.attraction"])
    messages = [
        _ai_call("geocode", {"address": "Paris"}, "c1"),
        _tool("geocode", _collection(feature), "c1"),
    ]

    assert places_from_tool_messages(messages) == []


def test_tool_message_name_is_used_without_assistant_index() -> None:
    messages = [
        _tool(
            "search_places",
            _collection(_feature("Poppies", categories=["catering.restaurant"])),
            "c1",
        )
    ]

    places = places_from_tool_messages(messages)

    assert places[0].category == "catering.restaurant"


def test_no_usable_payload_returns_empty() -> None:
    assert places_from_tool_messages([]) == []
    assert places_from_tool_messages([_tool("search_places", {"foo": 1}, "c1")]) == []


def test_extract_places_status_not_called() -> None:
    assert extract_places([]).status == STATUS_NOT_CALLED
    geocode = [_tool("geocode", _collection(_feature("Paris")), "c1")]
    assert extract_places(geocode).status == STATUS_NOT_CALLED


def test_extract_places_status_failed() -> None:
    error_message = ToolMessage(
        content="search failed",
        tool_call_id="c1",
        name="search_places",
        status="error",
    )
    messages = [_ai_call("search_places", {}, "c1"), error_message]
    assert extract_places(messages).status == STATUS_FAILED

    no_message = [_ai_call("search_places", {}, "c1")]
    assert extract_places(no_message).status == STATUS_FAILED


def test_extract_places_status_invalid() -> None:
    empty = [
        _ai_call("search_places", {}, "c1"),
        _tool("search_places", _collection(), "c1"),
    ]
    assert extract_places(empty).status == STATUS_INVALID

    unusable = [
        _ai_call("search_places", {}, "c1"),
        _tool("search_places", _collection(_feature("No Cat", categories=[])), "c1"),
    ]
    extraction = extract_places(unusable)

    assert extraction.status == STATUS_INVALID
    assert extraction.places == []

    # A payload arrived but did not parse into features: received-but-unreadable
    # is "invalid", never "failed" (so it must not trigger the LLM fallback).
    unreadable = [
        _ai_call("search_places", {}, "c1"),
        _tool("search_places", {}, "c1"),
    ]
    assert extract_places(unreadable).status == STATUS_INVALID

    bad_text = [
        _ai_call("search_places", {}, "c1"),
        ToolMessage(
            content=[{"type": "text", "text": "not json"}],
            tool_call_id="c1",
            name="search_places",
        ),
    ]
    assert extract_places(bad_text).status == STATUS_INVALID


def test_extract_places_reads_content_block_lists() -> None:
    # The installed LangChain MCP adapter delivers ToolMessage.content as a list
    # of content blocks, not a bare JSON string.
    messages = [
        _ai_call("search_places", {}, "c1"),
        ToolMessage(
            content=[
                {
                    "type": "text",
                    "text": json.dumps(
                        _collection(
                            _feature(
                                "Tower of London",
                                categories=["tourism.attraction"],
                                place_id="p1",
                            )
                        )
                    ),
                }
            ],
            tool_call_id="c1",
            name="search_places",
        ),
    ]

    extraction = extract_places(messages)

    assert extraction.status == STATUS_VALID
    assert [place.name for place in extraction.places] == ["Tower of London"]


def test_extract_places_status_valid() -> None:
    messages = [
        _ai_call("search_places", {}, "c1"),
        _tool(
            "search_places",
            _collection(_feature("Lemonia", categories=["catering.restaurant"])),
            "c1",
        ),
    ]

    extraction = extract_places(messages)

    assert extraction.status == STATUS_VALID
    assert len(extraction.places) == 1


def test_allows_llm_fallback_only_when_search_unavailable() -> None:
    assert allows_llm_fallback(STATUS_NOT_CALLED)
    assert allows_llm_fallback(STATUS_FAILED)
    assert not allows_llm_fallback(STATUS_INVALID)
    assert not allows_llm_fallback(STATUS_VALID)


def test_place_status_note_covers_degraded_states() -> None:
    assert place_status_note(STATUS_VALID) is None
    assert place_status_note(STATUS_INVALID)
    assert place_status_note(STATUS_NOT_CALLED)


def test_extracted_place_coordinates_are_verified() -> None:
    messages = [
        _ai_call("search_places", {}, "c1"),
        _tool(
            "search_places",
            _collection(_feature("Tower of London", categories=["tourism.attraction"])),
            "c1",
        ),
    ]

    places = extract_places(messages).places

    assert places[0].coordinates_verified is True


def test_merge_places_marks_llm_fallback_unverified() -> None:
    llm = [_place("Ghost", "tourism.attraction", lat=1.0, lon=2.0, verified=True)]

    merged = merge_places([], llm)

    assert merged[0].coordinates_verified is False


def test_merge_places_preserves_verified_coordinates_and_enriches() -> None:
    deterministic = [
        _place("Tower", "tourism.attraction", lat=51.5, lon=-0.1, verified=True)
    ]
    llm = [
        _place(
            "Tower",
            "tourism.attraction",
            lat=9.9,
            lon=9.9,
            description="A historic tower",
            verified=True,
        )
    ]

    merged = merge_places(deterministic, llm)

    assert merged[0].coordinates_verified is True
    assert (merged[0].latitude, merged[0].longitude) == (51.5, -0.1)
    assert merged[0].description == "A historic tower"


def _place(
    name: str,
    category: str,
    *,
    lat: float = 1.0,
    lon: float = 2.0,
    description: str | None = None,
    rating: float | None = None,
    verified: bool = False,
) -> Place:
    return Place(
        name=name,
        category=category,
        latitude=lat,
        longitude=lon,
        description=description,
        rating=rating,
        coordinates_verified=verified,
    )


def test_merge_places_keeps_deterministic_fields_and_enriches_annotations() -> None:
    deterministic = [
        _place("Kirkaldy Testing Museum", "entertainment.museum", lat=51.5, lon=-0.1)
    ]
    llm = [
        _place(
            "Kirkaldy Testing Museum",
            "catering.restaurant",
            lat=9.9,
            lon=9.9,
            description="A small engineering museum",
            rating=4.4,
        )
    ]

    merged = merge_places(deterministic, llm)

    assert len(merged) == 1
    assert merged[0].category == "entertainment.museum"
    assert (merged[0].latitude, merged[0].longitude) == (51.5, -0.1)
    assert merged[0].description == "A small engineering museum"
    assert merged[0].rating == 4.4


def test_merge_places_drops_unmatched_llm_places() -> None:
    deterministic = [_place("Real Museum", "entertainment.museum")]
    llm = [_place("Invented Ghost Place", "tourism.attraction")]

    merged = merge_places(deterministic, llm)

    assert [place.name for place in merged] == ["Real Museum"]


def test_merge_places_falls_back_to_llm_when_none_extracted() -> None:
    llm = [_place("Only From Model", "tourism.attraction")]

    merged = merge_places([], llm)

    assert [place.name for place in merged] == ["Only From Model"]


def test_normalize_name_collapses_and_lowercases() -> None:
    assert normalize_name("  Tower   of London ") == "tower of london"


def test_extracts_place_id() -> None:
    messages = [
        _ai_call("search_places", {"categories": ["tourism.attraction"]}, "c1"),
        _tool(
            "search_places",
            _collection(
                _feature(
                    "Tower",
                    place_id="abc123",
                    categories=["tourism.attraction"],
                )
            ),
            "c1",
        ),
    ]

    place = places_from_tool_messages(messages)[0]

    assert place.place_id == "abc123"


def test_extracts_place_id_is_optional() -> None:
    messages = [
        _ai_call("search_places", {"categories": ["tourism.attraction"]}, "c1"),
        _tool(
            "search_places",
            _collection(_feature("Tower", categories=["tourism.attraction"])),
            "c1",
        ),
    ]

    place = places_from_tool_messages(messages)[0]

    assert place.place_id is None


def _details_feature(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "Feature", "properties": properties}


def test_place_details_returns_available_fields() -> None:
    data = _collection(
        _details_feature(
            {
                "place_id": "abc",
                "name": "Museum",
                "categories": ["entertainment.museum"],
                "formatted": "1 Main St, London",
                "lat": 51.5,
                "lon": -0.12,
                "website": "https://museum.example",
                "opening_hours": "Mo-Fr 09:00-17:00",
                "contact": {"phone": "+44 20 0000", "email": "hi@museum.example"},
                "wikipedia": "https://en.wikipedia.org/wiki/Museum",
            }
        )
    )

    details = place_details_from_response(data, "requested-id")

    assert details is not None
    assert details.place_id == "abc"
    assert details.name == "Museum"
    assert details.category == "entertainment.museum"
    assert details.address == "1 Main St, London"
    assert details.latitude == 51.5
    assert details.longitude == -0.12
    assert details.website == "https://museum.example"
    assert details.opening_hours == "Mo-Fr 09:00-17:00"
    assert details.phone == "+44 20 0000"
    assert details.email == "hi@museum.example"
    assert details.wikipedia == "https://en.wikipedia.org/wiki/Museum"


def test_place_details_only_sets_present_fields() -> None:
    data = _collection(_details_feature({"name": "Mystery"}))

    details = place_details_from_response(data, "requested-id")

    assert details is not None
    assert details.place_id == "requested-id"
    assert details.name == "Mystery"
    assert details.category is None
    assert details.address is None
    assert details.latitude is None
    assert details.longitude is None
    assert details.website is None
    assert details.opening_hours is None
    assert details.phone is None
    assert details.email is None
    assert details.wikipedia is None


def test_place_details_uses_geometry_coordinates() -> None:
    data = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "Located"},
                "geometry": {"type": "Point", "coordinates": [-0.12, 51.5]},
            }
        ],
    }

    details = place_details_from_response(data, "id")

    assert details is not None
    assert details.longitude == -0.12
    assert details.latitude == 51.5


def test_place_details_address_falls_back_to_address_lines() -> None:
    data = _collection(
        _details_feature(
            {
                "name": "Addr",
                "address_line1": "1 Main St",
                "address_line2": "London",
            }
        )
    )

    details = place_details_from_response(data, "id")

    assert details is not None
    assert details.address == "1 Main St, London"


def test_place_details_drops_out_of_range_coordinates() -> None:
    data = _collection(_details_feature({"name": "Bad", "lat": 999, "lon": 999}))

    details = place_details_from_response(data, "id")

    assert details is not None
    assert details.latitude is None
    assert details.longitude is None


def test_place_details_returns_none_without_features() -> None:
    assert place_details_from_response({"features": []}, "id") is None
    assert place_details_from_response({}, "id") is None
    assert place_details_from_response("nonsense", "id") is None
    assert place_details_from_response({"features": ["x"]}, "id") is None


def _city_feature(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "Feature", "properties": properties}


def test_city_suggestions_returns_needed_fields_only() -> None:
    data = _collection(
        _city_feature(
            {
                "city": "Paris",
                "country": "France",
                "country_code": "fr",
                "lat": 48.8566,
                "lon": 2.3522,
                "formatted": "Paris, France",
                "state": "Île-de-France",
                "postcode": "75001",
            }
        )
    )

    suggestions = city_suggestions_from_response(data)

    assert len(suggestions) == 1
    assert suggestions[0].model_dump() == {
        "name": "Paris",
        "country": "France",
        "country_code": "fr",
        "latitude": 48.8566,
        "longitude": 2.3522,
    }


def test_city_suggestions_fall_back_to_name_fields() -> None:
    data = _collection(
        _city_feature(
            {
                "name": "Kraków",
                "country": "Poland",
                "country_code": "pl",
                "lat": 50.06,
                "lon": 19.94,
            }
        ),
        _city_feature(
            {
                "address_line1": "Lyon",
                "country": "France",
                "country_code": "fr",
                "lat": 45.76,
                "lon": 4.83,
            }
        ),
    )

    names = [suggestion.name for suggestion in city_suggestions_from_response(data)]

    assert names == ["Kraków", "Lyon"]


def test_city_suggestions_skips_unusable_features() -> None:
    data = _collection(
        _city_feature({"country": "France", "country_code": "fr", "lat": 1, "lon": 1}),
        _city_feature({"city": "Nowhere", "country": "France", "country_code": "fr"}),
        _city_feature(
            {"city": "OOB", "country": "France", "country_code": "fr", "lat": 999}
        ),
        _city_feature({"city": "NoCountry", "lat": 1, "lon": 1}),
    )

    assert city_suggestions_from_response(data) == []


def test_city_suggestions_collapse_duplicates() -> None:
    properties = {
        "city": "Paris",
        "country": "France",
        "country_code": "fr",
        "lat": 48.8566,
        "lon": 2.3522,
    }
    data = _collection(_city_feature(properties), _city_feature(dict(properties)))

    assert len(city_suggestions_from_response(data)) == 1


def test_city_suggestions_returns_empty_list_when_unreadable() -> None:
    assert city_suggestions_from_response({}) == []
    assert city_suggestions_from_response("nonsense") == []
    assert city_suggestions_from_response({"features": "nope"}) == []


def _city_suggestion_properties(name: str, **overrides: Any) -> dict[str, Any]:
    properties: dict[str, Any] = {
        "city": name,
        "country": "Poland",
        "country_code": "pl",
        "lat": 52.0,
        "lon": 21.0,
    }
    properties.update(overrides)
    return properties


def test_city_suggestions_drop_unrelated_fuzzy_matches() -> None:
    # Geoapify's fuzzy autocomplete pads "war" with unrelated places; only the
    # name-relevant match should survive.
    data = _collection(
        _city_feature(_city_suggestion_properties("Warsaw")),
        _city_feature(_city_suggestion_properties("Karlovy Vary")),
        _city_feature(_city_suggestion_properties("Varanasi")),
    )

    suggestions = city_suggestions_from_response(data, "war")

    assert [suggestion.name for suggestion in suggestions] == ["Warsaw"]


def test_city_suggestions_keep_word_prefix_matches() -> None:
    data = _collection(
        _city_feature(_city_suggestion_properties("Warka")),
        _city_feature(_city_suggestion_properties("Lidzbark Warmiński")),
    )

    suggestions = city_suggestions_from_response(data, "war")

    assert [suggestion.name for suggestion in suggestions] == [
        "Warka",
        "Lidzbark Warmiński",
    ]


def test_city_suggestions_match_ignores_case_and_diacritics() -> None:
    data = _collection(_city_feature(_city_suggestion_properties("São Paulo")))

    suggestions = city_suggestions_from_response(data, "SAO")

    assert [suggestion.name for suggestion in suggestions] == ["São Paulo"]
