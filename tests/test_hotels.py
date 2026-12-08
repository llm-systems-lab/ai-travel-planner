"""Tests for hotel ranking (pure Python, no external calls)."""

import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from travel_agent.hotels import (
    MAX_HOTELS,
    MAX_HOTELS_PER_CATEGORY,
    STATUS_AVAILABLE,
    STATUS_FAILED,
    STATUS_NO_RESULTS,
    categorize_hotels,
    dedupe_hotels,
    extract_hotels,
    hotel_from_property,
    hotel_quality_scores,
    hotels_from_tool_messages,
    parse_price,
    rank_hotels,
)
from travel_agent.schemas import HotelOption, Place, TravelRequest


def make_request(**overrides: Any) -> TravelRequest:
    base: dict[str, Any] = {
        "origin": "Warsaw, Poland",
        "destination": "London, United Kingdom",
        "departure_date": date(2026, 12, 15),
        "return_date": date(2026, 12, 18),
        "adults": 1,
        "currency": "PLN",
    }
    base.update(overrides)
    return TravelRequest(**base)


def make_hotel(name: str, **overrides: Any) -> HotelOption:
    base: dict[str, Any] = {
        "name": name,
        "currency": "PLN",
        "check_in_date": date(2026, 12, 15),
        "check_out_date": date(2026, 12, 18),
    }
    base.update(overrides)
    return HotelOption(**base)


def test_rank_hotels_orders_by_rating_and_price() -> None:
    good = make_hotel("Good", price_per_night=Decimal("200"), rating=4.8)
    bad = make_hotel("Bad", price_per_night=Decimal("900"), rating=2.0)

    ranked = rank_hotels([bad, good], make_request())

    assert [hotel.name for hotel in ranked] == ["Good", "Bad"]


def test_rank_hotels_cheaper_hotel_scores_higher() -> None:
    cheap = make_hotel("Cheap", price_per_night=Decimal("150"))
    pricey = make_hotel("Pricey", price_per_night=Decimal("900"))

    ranked = rank_hotels([pricey, cheap], make_request())

    assert ranked[0].name == "Cheap"


def test_rank_hotels_total_budget_does_not_affect_ranking() -> None:
    cheap = make_hotel("Cheap", price_per_night=Decimal("150"))
    pricey = make_hotel("Pricey", price_per_night=Decimal("900"))

    without = rank_hotels([pricey, cheap], make_request())
    with_budget = rank_hotels([pricey, cheap], make_request(total_budget=600.0))

    assert [hotel.name for hotel in without] == [hotel.name for hotel in with_budget]


def test_rank_hotels_all_equal_prices_are_neutral() -> None:
    first = make_hotel("First", price_per_night=Decimal("200"), rating=4.0)
    second = make_hotel("Second", price_per_night=Decimal("200"), rating=4.0)

    ranked = rank_hotels([first, second], make_request())

    assert {hotel.name for hotel in ranked} == {"First", "Second"}


def test_rank_hotels_single_hotel_in_currency_group() -> None:
    only = make_hotel("Only", price_per_night=Decimal("500"), currency="EUR")

    ranked = rank_hotels([only], make_request())

    assert ranked == [only]


def test_rank_hotels_ranks_currencies_independently() -> None:
    cheap_eur = make_hotel("CheapEUR", price_per_night=Decimal("50"), currency="EUR")
    pricey_eur = make_hotel("PriceyEUR", price_per_night=Decimal("500"), currency="EUR")
    cheap_pln = make_hotel("CheapPLN", price_per_night=Decimal("100"))
    pricey_pln = make_hotel("PriceyPLN", price_per_night=Decimal("900"))

    ranked = rank_hotels([pricey_eur, pricey_pln, cheap_eur, cheap_pln], make_request())

    names = [hotel.name for hotel in ranked]
    assert names.index("CheapEUR") < names.index("PriceyEUR")
    assert names.index("CheapPLN") < names.index("PriceyPLN")


def test_rank_hotels_unknown_currency_is_neutral() -> None:
    unknown = make_hotel("Unknown", price_per_night=Decimal("50"), currency=None)
    known = make_hotel("Known", price_per_night=Decimal("500"))

    ranked = rank_hotels([known, unknown], make_request())

    # The unknown-currency hotel is not treated as the cheapest.
    assert ranked[0].name == "Known"


def test_rank_hotels_missing_price_is_neutral() -> None:
    priced = make_hotel("Priced", price_per_night=Decimal("200"), rating=4.0)
    unpriced = make_hotel("Unpriced", rating=4.0)

    ranked = rank_hotels([unpriced, priced], make_request())

    assert {hotel.name for hotel in ranked} == {"Priced", "Unpriced"}


def test_rank_hotels_respects_preferences() -> None:
    plain = make_hotel("Plain", price_per_night=Decimal("200"), rating=4.5)
    preferred = make_hotel(
        "Central Spa",
        price_per_night=Decimal("200"),
        rating=4.5,
        amenities=["spa", "central"],
    )

    ranked = rank_hotels([plain, preferred], make_request(hotel_preferences=["spa"]))

    assert ranked[0].name == "Central Spa"


def test_rank_hotels_handles_missing_optional_fields() -> None:
    no_rating = make_hotel("NoRating", price_per_night=Decimal("200"))

    ranked = rank_hotels([no_rating], make_request())

    assert ranked == [no_rating]


def test_rank_hotels_returns_empty_for_no_hotels() -> None:
    assert rank_hotels([], make_request()) == []


def test_rank_hotels_preserves_currency_and_price() -> None:
    hotel = make_hotel("Euro", price_per_night=Decimal("90"), currency="EUR")

    ranked = rank_hotels([hotel], make_request(currency="PLN"))

    assert ranked[0].currency == "EUR"
    assert ranked[0].price_per_night == Decimal("90")


def test_rank_hotels_limits_to_max() -> None:
    hotels = [
        make_hotel(f"Hotel {index}", price_per_night=Decimal(100 + index), rating=4.0)
        for index in range(18)
    ]

    ranked = rank_hotels(hotels, make_request())

    assert len(ranked) == MAX_HOTELS


def test_rank_hotels_keeps_unpriced_hotels() -> None:
    priced = make_hotel("Priced", price_per_night=Decimal("200"))
    unpriced = make_hotel("Unpriced")

    ranked = rank_hotels([unpriced, priced], make_request())

    assert {hotel.name for hotel in ranked} == {"Priced", "Unpriced"}


def test_rank_hotels_keeps_unpriced_when_none_are_priced() -> None:
    first = make_hotel("First")
    second = make_hotel("Second")

    ranked = rank_hotels([first, second], make_request())

    assert {hotel.name for hotel in ranked} == {"First", "Second"}


def test_rank_hotels_prefers_closer_to_places() -> None:
    near = make_hotel(
        "Near",
        price_per_night=Decimal("200"),
        rating=4.0,
        latitude=51.5074,
        longitude=-0.1278,
    )
    far = make_hotel(
        "Far",
        price_per_night=Decimal("200"),
        rating=4.0,
        latitude=52.5,
        longitude=1.0,
    )
    places = [
        Place(
            name="Tower",
            category="tourism.attraction",
            latitude=51.5074,
            longitude=-0.1278,
        )
    ]

    ranked = rank_hotels([far, near], make_request(), places=places)

    assert ranked[0].name == "Near"


def test_rank_hotels_prefers_city_centre() -> None:
    near = make_hotel(
        "Near",
        price_per_night=Decimal("200"),
        rating=4.0,
        latitude=51.5074,
        longitude=-0.1278,
    )
    far = make_hotel(
        "Far",
        price_per_night=Decimal("200"),
        rating=4.0,
        latitude=52.5,
        longitude=1.0,
    )

    ranked = rank_hotels([far, near], make_request(), city_centre=(51.5074, -0.1278))

    assert ranked[0].name == "Near"


def test_rank_hotels_uses_reviews_and_class() -> None:
    better = make_hotel(
        "Better",
        price_per_night=Decimal("200"),
        rating=4.0,
        review_count=1500,
        hotel_class=5,
    )
    worse = make_hotel(
        "Worse",
        price_per_night=Decimal("200"),
        rating=4.0,
        review_count=10,
        hotel_class=2,
    )

    ranked = rank_hotels([worse, better], make_request())

    assert ranked[0].name == "Better"


def test_rank_hotels_missing_coordinates_does_not_crash() -> None:
    hotel = make_hotel("NoCoords", price_per_night=Decimal("200"), rating=4.0)

    ranked = rank_hotels([hotel], make_request(), city_centre=(51.5, -0.1), places=None)

    assert ranked == [hotel]


def test_parse_price_variants() -> None:
    # ``$`` is ambiguous (USD, CAD, AUD, ...), so no currency is asserted.
    assert parse_price("$1,234") == (Decimal("1234"), None)
    assert parse_price("€90") == (Decimal("90"), "EUR")
    assert parse_price("£90") == (Decimal("90"), "GBP")
    assert parse_price("PLN 250") == (Decimal("250"), "PLN")
    assert parse_price("no price") is None
    assert parse_price(None) is None


def test_hotel_from_property_extracts_fields() -> None:
    prop = {
        "name": "Central Hotel",
        "link": "https://hotel.example",
        "gps_coordinates": {"latitude": 51.5, "longitude": -0.1},
        "overall_rating": 4.5,
        "reviews": 1200,
        "extracted_hotel_class": 4,
        "rate_per_night": {"lowest": "$120"},
        "total_rate": {"lowest": "$360"},
        "prices": [{"source": "Booking", "link": "https://booking.example/hotel"}],
        "amenities": ["spa"],
    }

    hotel = hotel_from_property(
        prop,
        check_in_date=date(2026, 12, 15),
        check_out_date=date(2026, 12, 18),
    )

    assert hotel is not None
    assert hotel.name == "Central Hotel"
    assert hotel.rating == 4.5
    assert hotel.review_count == 1200
    assert hotel.hotel_class == 4
    assert hotel.price_per_night == Decimal("120")
    assert hotel.price_total == Decimal("360")
    # A bare ``$`` is ambiguous and must not be interpreted as USD.
    assert hotel.currency is None
    assert hotel.website_url == "https://hotel.example"
    assert hotel.booking_url == "https://booking.example/hotel"


def test_hotel_from_property_extracts_images() -> None:
    prop = {
        "name": "Central Hotel",
        "images": [
            {
                "thumbnail": "https://img.example/thumb.jpg",
                "original_image": "https://img.example/full.jpg",
            },
            "https://img.example/third.jpg",
        ],
    }

    hotel = hotel_from_property(
        prop, check_in_date=date(2026, 12, 15), check_out_date=date(2026, 12, 18)
    )

    assert hotel is not None
    assert hotel.images == [
        "https://img.example/full.jpg",
        "https://img.example/thumb.jpg",
        "https://img.example/third.jpg",
    ]


def test_hotel_from_property_images_are_verified_urls_only() -> None:
    prop = {
        "name": "Central Hotel",
        "images": [
            {"thumbnail": "/relative/path.jpg", "original_image": "not-a-url"},
            {"thumbnail": "https://img.example/ok.jpg"},
            {"unexpected": "https://img.example/ignored.jpg"},
            123,
        ],
    }

    hotel = hotel_from_property(
        prop, check_in_date=date(2026, 12, 15), check_out_date=date(2026, 12, 18)
    )

    assert hotel is not None
    assert hotel.images == ["https://img.example/ok.jpg"]


def test_hotel_from_property_images_default_to_empty() -> None:
    hotel = hotel_from_property(
        {"name": "Central Hotel"},
        check_in_date=date(2026, 12, 15),
        check_out_date=date(2026, 12, 18),
    )

    assert hotel is not None
    assert hotel.images == []


def _priced_hotel(name: str, price_total: str | None) -> HotelOption:
    return HotelOption(
        name=name,
        currency="EUR",
        check_in_date=date(2026, 12, 15),
        check_out_date=date(2026, 12, 18),
        price_total=Decimal(price_total) if price_total is not None else None,
        latitude=1.0,
        longitude=2.0,
    )


def test_dedupe_hotels_keeps_cheapest_priced_occurrence() -> None:
    deduped = dedupe_hotels(
        [_priced_hotel("Same Hotel", "400"), _priced_hotel("Same Hotel", "250")]
    )

    assert len(deduped) == 1
    assert deduped[0].price_total == Decimal("250")


def test_dedupe_hotels_prefers_priced_over_unpriced() -> None:
    deduped = dedupe_hotels(
        [_priced_hotel("Same Hotel", None), _priced_hotel("Same Hotel", "250")]
    )

    assert len(deduped) == 1
    assert deduped[0].price_total == Decimal("250")


def test_dedupe_hotels_keeps_distinct_hotels() -> None:
    deduped = dedupe_hotels(
        [_priced_hotel("Hotel A", "100"), _priced_hotel("Hotel B", "100")]
    )

    assert [hotel.name for hotel in deduped] == ["Hotel A", "Hotel B"]


def test_hotel_from_property_explicit_currency_code() -> None:
    prop = {"name": "Central Hotel", "currency": "EUR", "total_rate": "$360"}

    hotel = hotel_from_property(
        prop, check_in_date=date(2026, 12, 15), check_out_date=date(2026, 12, 18)
    )

    assert hotel is not None
    assert hotel.currency == "EUR"


def test_hotel_from_property_price_currency_code() -> None:
    prop = {
        "name": "Central Hotel",
        "total_rate": {"lowest": "$360", "currency": "usd"},
    }

    hotel = hotel_from_property(
        prop, check_in_date=date(2026, 12, 15), check_out_date=date(2026, 12, 18)
    )

    assert hotel is not None
    assert hotel.currency == "USD"


def test_hotel_from_property_eur_symbol() -> None:
    prop = {"name": "Central Hotel", "total_rate": "€360"}

    hotel = hotel_from_property(
        prop, check_in_date=date(2026, 12, 15), check_out_date=date(2026, 12, 18)
    )

    assert hotel is not None
    assert hotel.currency == "EUR"


def test_hotel_from_property_gbp_symbol() -> None:
    prop = {"name": "Central Hotel", "rate_per_night": "£120"}

    hotel = hotel_from_property(
        prop, check_in_date=date(2026, 12, 15), check_out_date=date(2026, 12, 18)
    )

    assert hotel is not None
    assert hotel.currency == "GBP"


def test_hotel_from_property_ambiguous_dollar_and_no_evidence() -> None:
    prop = {"name": "Central Hotel", "total_rate": "$360"}

    hotel = hotel_from_property(
        prop, check_in_date=date(2026, 12, 15), check_out_date=date(2026, 12, 18)
    )

    assert hotel is not None
    assert hotel.price_total == Decimal("360")
    assert hotel.currency is None


def test_hotel_from_property_missing_currency_information() -> None:
    prop = {"name": "Central Hotel", "total_rate": "360"}

    hotel = hotel_from_property(
        prop, check_in_date=date(2026, 12, 15), check_out_date=date(2026, 12, 18)
    )

    assert hotel is not None
    assert hotel.currency is None


def test_hotel_from_property_confirmed_default_currency() -> None:
    prop = {"name": "Central Hotel", "total_rate": "$360"}

    hotel = hotel_from_property(
        prop,
        check_in_date=date(2026, 12, 15),
        check_out_date=date(2026, 12, 18),
        default_currency="EUR",
    )

    assert hotel is not None
    assert hotel.currency == "EUR"


def test_hotel_from_property_explicit_code_beats_default_currency() -> None:
    prop = {"name": "Central Hotel", "currency": "USD", "total_rate": "$360"}

    hotel = hotel_from_property(
        prop,
        check_in_date=date(2026, 12, 15),
        check_out_date=date(2026, 12, 18),
        default_currency="EUR",
    )

    assert hotel is not None
    assert hotel.currency == "USD"


def test_hotel_from_property_without_urls_or_price() -> None:
    prop = {"name": "Basic", "gps_coordinates": {"latitude": 1.0, "longitude": 2.0}}

    hotel = hotel_from_property(
        prop,
        check_in_date=date(2026, 12, 15),
        check_out_date=date(2026, 12, 18),
    )

    assert hotel is not None
    assert hotel.website_url is None
    assert hotel.booking_url is None
    assert hotel.price_per_night is None
    assert hotel.currency is None


def test_hotels_from_tool_messages_maps_records() -> None:
    record = {
        "name": "Central Hotel",
        "currency": "USD",
        "check_in_date": "2026-12-15",
        "check_out_date": "2026-12-18",
        "price_per_night": "120",
        "rating": 4.5,
        "review_count": 1200,
        "hotel_class": 4,
        "website_url": "https://hotel.example",
        "booking_url": "https://booking.example/hotel",
        "latitude": 51.5,
        "longitude": -0.1,
    }
    message = SimpleNamespace(
        content=json.dumps({"properties": [], "hotels": [record]})
    )

    hotels = hotels_from_tool_messages([message])

    assert len(hotels) == 1
    hotel = hotels[0]
    assert hotel.name == "Central Hotel"
    assert hotel.currency == "USD"
    assert hotel.price_per_night == Decimal("120")
    assert hotel.rating == 4.5
    assert hotel.review_count == 1200
    assert hotel.hotel_class == 4
    assert hotel.website_url == "https://hotel.example"
    assert hotel.booking_url == "https://booking.example/hotel"
    assert hotel.latitude == 51.5


def test_hotels_from_tool_messages_returns_empty_without_records() -> None:
    message = SimpleNamespace(content=json.dumps({"properties": []}))

    assert hotels_from_tool_messages([message]) == []


def test_hotels_from_tool_messages_skips_invalid_records() -> None:
    message = SimpleNamespace(content=json.dumps({"hotels": [{"name": "Bad"}]}))

    assert hotels_from_tool_messages([message]) == []


def test_hotels_from_tool_messages_reads_content_blocks() -> None:
    record = {
        "name": "Central Hotel",
        "currency": "USD",
        "check_in_date": "2026-12-15",
        "check_out_date": "2026-12-18",
        "price_per_night": "120",
    }
    # The installed LangChain MCP adapter delivers content as content blocks.
    message = SimpleNamespace(
        content=[{"type": "text", "text": json.dumps({"hotels": [record]})}]
    )

    hotels = hotels_from_tool_messages([message])

    assert [hotel.name for hotel in hotels] == ["Central Hotel"]


def _extract_hotels_message(payload: Any) -> Any:
    return SimpleNamespace(
        content=json.dumps(payload), name="travel-search_search_hotels"
    )


def test_extract_hotels_malformed_is_failed() -> None:
    extraction = extract_hotels(
        [_extract_hotels_message({"status": "malformed", "message": "bad"})]
    )

    assert extraction.status == STATUS_FAILED
    assert extraction.hotels == []


def test_extract_hotels_empty_is_no_results() -> None:
    extraction = extract_hotels([_extract_hotels_message({"hotels": []})])

    assert extraction.status == STATUS_NO_RESULTS


def test_extract_hotels_present_is_available() -> None:
    record = {
        "name": "Central Hotel",
        "currency": "PLN",
        "check_in_date": "2026-12-15",
        "check_out_date": "2026-12-17",
        "price_total": "800",
    }

    extraction = extract_hotels([_extract_hotels_message({"hotels": [record]})])

    assert extraction.status == STATUS_AVAILABLE
    assert [hotel.name for hotel in extraction.hotels] == ["Central Hotel"]


# --- Presentation categories (Budget / Comfort / Premium) -------------------


def test_categorize_hotels_always_returns_three_categories() -> None:
    groups = categorize_hotels([make_hotel("H0"), make_hotel("H1")], make_request())

    assert set(groups) == {"Budget", "Comfort", "Premium"}


def test_categorize_hotels_empty_returns_three_empty_categories() -> None:
    groups = categorize_hotels([], make_request())

    assert groups == {"Budget": [], "Comfort": [], "Premium": []}


def test_categorize_hotels_uses_quality_signals() -> None:
    high = make_hotel("High", rating=5.0, hotel_class=5, review_count=2000)
    low = make_hotel("Low", rating=1.0, hotel_class=1, review_count=0)

    groups = categorize_hotels([high, low], make_request())

    assert groups["Premium"] == [high]
    assert groups["Budget"] == [low]


def test_categorize_hotels_over_budget_is_not_automatically_premium() -> None:
    # Both hotels cost the same over-budget amount; only the genuinely high-
    # quality one is Premium, the poor one is not promoted by price alone.
    lux = make_hotel(
        "Lux",
        price_total=Decimal("400"),
        rating=5.0,
        hotel_class=5,
        review_count=2000,
    )
    poor = make_hotel(
        "Poor",
        price_total=Decimal("400"),
        rating=1.0,
        hotel_class=1,
        review_count=0,
    )

    groups = categorize_hotels(
        [lux, poor], make_request(total_budget=500.0), reference_budget=Decimal("100")
    )

    assert groups["Premium"] == [lux]
    assert poor not in groups["Premium"]


def test_categorize_hotels_neutral_quality_over_budget_is_not_premium() -> None:
    # A lone hotel has no quality spread (neutral 0.5), so an over-budget price
    # must not promote it to Premium on price alone.
    hotel = make_hotel("Only", price_total=Decimal("400"))

    groups = categorize_hotels(
        [hotel], make_request(total_budget=500.0), reference_budget=Decimal("100")
    )

    assert groups["Premium"] == []
    assert groups["Comfort"] == [hotel]


def test_categorize_hotels_preserves_unpriced_and_other_currency() -> None:
    eur = make_hotel("EUR", price_total=Decimal("100"))
    usd = make_hotel("USD", price_total=Decimal("100"), currency="USD")
    unpriced = make_hotel("NoPrice")

    groups = categorize_hotels([eur, usd, unpriced], make_request())

    names = {hotel.name for category in groups.values() for hotel in category}
    assert names == {"EUR", "USD", "NoPrice"}


def test_categorize_hotels_ranks_by_quality_within_category() -> None:
    hotels = [
        make_hotel(
            "A",
            rating=5.0,
            hotel_class=5,
            review_count=2000,
            price_total=Decimal("100"),
        ),
        make_hotel(
            "B",
            rating=3.0,
            hotel_class=3,
            review_count=500,
            price_total=Decimal("120"),
        ),
        make_hotel(
            "C",
            rating=1.0,
            hotel_class=1,
            review_count=0,
            price_total=Decimal("140"),
        ),
    ]
    request = make_request()
    groups = categorize_hotels(hotels, request)
    scores = {
        hotel.name: score
        for hotel, score in zip(
            hotels, hotel_quality_scores(hotels, request), strict=True
        )
    }

    for category in ("Budget", "Comfort", "Premium"):
        ordered = [scores[hotel.name] for hotel in groups[category]]
        assert ordered == sorted(ordered, reverse=True)


def _identical_hotels(count: int) -> list[HotelOption]:
    # Same quality and price => neutral scores => all land in one category
    # (Comfort), in input order, which makes capping behaviour deterministic.
    return [
        make_hotel(f"H{index}", rating=4.0, hotel_class=4, review_count=100)
        for index in range(count)
    ]


def test_categorize_hotels_caps_each_category_to_the_display_limit() -> None:
    groups = categorize_hotels(
        _identical_hotels(8), make_request(), limit=MAX_HOTELS_PER_CATEGORY
    )

    assert set(groups) == {"Budget", "Comfort", "Premium"}
    assert len(groups["Comfort"]) == MAX_HOTELS_PER_CATEGORY


def test_categorize_hotels_without_limit_keeps_every_hotel() -> None:
    groups = categorize_hotels(_identical_hotels(8), make_request())

    assert len(groups["Comfort"]) == 8


def test_categorize_hotels_cap_preserves_rank_and_drops_lowest() -> None:
    groups = categorize_hotels(_identical_hotels(7), make_request(), limit=5)

    assert [hotel.name for hotel in groups["Comfort"]] == [
        "H0",
        "H1",
        "H2",
        "H3",
        "H4",
    ]


def test_categorize_hotels_cap_never_drops_a_must_include_hotel() -> None:
    hotels = _identical_hotels(7)
    kept = hotels[6]

    groups = categorize_hotels(
        hotels, make_request(), limit=5, must_include=[kept]
    )

    comfort = groups["Comfort"]
    assert len(comfort) == 5
    assert kept in comfort
    # The lowest-ranked shown hotel makes room for the must-keep one, and the
    # ranked order is preserved.
    assert hotels[4] not in comfort
    assert [hotel.name for hotel in comfort] == ["H0", "H1", "H2", "H3", "H6"]


# --- Stable hotel identifiers ------------------------------------------------


def test_hotel_id_is_deterministic_and_content_derived() -> None:
    first = make_hotel("Hotel A", price_total=Decimal("100"))
    same = make_hotel("Hotel A", price_total=Decimal("100"))
    other = make_hotel("Hotel B", price_total=Decimal("100"))

    assert first.id
    assert first.id == same.id
    assert first.id != other.id
    # A content change yields a different id.
    changed = make_hotel("Hotel A", price_total=Decimal("200"))
    assert changed.id != first.id
