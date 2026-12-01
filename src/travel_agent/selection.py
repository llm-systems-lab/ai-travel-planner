"""Deterministic combined flight + hotel selection for a trip budget.

Runs after both research agents and before itinerary generation. It pairs the
researched flights and hotels, keeps the total within the requested budget when
prices are comparable, and otherwise prefers overall quality. Price is treated
as a ceiling, not a spending target: leaving budget unspent is never penalised.
No API or LLM calls.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from travel_agent.flights import flight_quality_scores
from travel_agent.hotels import MAX_HOTELS, hotel_quality_scores
from travel_agent.schemas import FlightOption, HotelOption, Place, TravelRequest

# Upper bound on the number of combinations offered to the Selection Agent, to
# keep the prompt compact.
MAX_CANDIDATES = 15


@dataclass(frozen=True)
class TransportSelection:
    """A combined selection of flight and hotel options for one trip."""

    flights: list[FlightOption] = field(default_factory=list)
    hotels: list[HotelOption] = field(default_factory=list)
    selected_flight: FlightOption | None = None
    selected_hotel: HotelOption | None = None
    notes: list[str] = field(default_factory=list)


def _comparable_total(
    flight: FlightOption, hotel: HotelOption, currency: str
) -> Decimal | None:
    """Return ``flight + hotel`` when both are priced in ``currency``.

    Amounts in other currencies, or a hotel without a total price, are not
    comparable and return ``None`` so they are never added or compared.
    """
    if flight.currency != currency or hotel.currency != currency:
        return None
    if hotel.price_total is None:
        return None
    return flight.price + hotel.price_total


def _best_quality(candidates: list[tuple[Decimal, float, int, int]]) -> tuple[int, int]:
    """Pick the highest-quality candidate; break ties by lower total, then order."""
    best = max(
        candidates,
        key=lambda item: (item[1], -item[0], -item[2], -item[3]),
    )
    return best[2], best[3]


def _ordered(items: list[Any], chosen: int | None, scores: list[float]) -> list[Any]:
    """Put the chosen item first, then the rest by descending quality."""
    return [
        items[index]
        for index in sorted(
            range(len(items)),
            key=lambda index: (index != chosen, -scores[index], index),
        )
    ]


def select_transport_options(
    flights: list[FlightOption],
    hotels: list[HotelOption],
    request: TravelRequest,
    places: list[Place] | None = None,
    city_centre: tuple[float, float] | None = None,
) -> TransportSelection:
    """Select the best affordable flight + hotel combination.

    * When a ``total_budget`` is set and a fully priced-in-``currency``
      combination exists, only combinations at or below the budget are eligible;
      among them the highest overall quality wins (flight stops/duration plus
      hotel rating, class, reviews, location and preferences), tie-broken by
      lower total then original order.
    * When no combination fits, the cheapest available combination is chosen and
      a note explains the budget was not met (it is never silently exceeded).
    * When a budget is set but prices are not all comparable (missing totals or
      mixed currencies), the budget is not enforced and a note says so; amounts
      are never added or compared across currencies.
    * Without a budget, the highest-quality combination is chosen.

    The returned lists put the chosen combination first, then the remaining
    options by quality; hotels are capped at :data:`MAX_HOTELS`.
    """
    flights = list(flights)
    hotels = list(hotels)
    if not flights and not hotels:
        return TransportSelection()

    flight_scores = flight_quality_scores(flights)
    hotel_scores = hotel_quality_scores(hotels, request, places, city_centre)
    currency = request.currency
    budget = (
        Decimal(str(request.total_budget)) if request.total_budget is not None else None
    )

    candidates: list[tuple[Decimal, float, int, int]] = []
    for flight_index, flight in enumerate(flights):
        for hotel_index, hotel in enumerate(hotels):
            total = _comparable_total(flight, hotel, currency)
            if total is None:
                continue
            quality = flight_scores[flight_index] + hotel_scores[hotel_index]
            candidates.append((total, quality, flight_index, hotel_index))

    notes: list[str] = []
    chosen: tuple[int, int] | None = None
    if candidates:
        if budget is None:
            chosen = _best_quality(candidates)
        else:
            affordable = [item for item in candidates if item[0] <= budget]
            if affordable:
                chosen = _best_quality(affordable)
            else:
                cheapest = min(
                    candidates,
                    key=lambda item: (item[0], -item[1], item[2], item[3]),
                )
                chosen = (cheapest[2], cheapest[3])
                notes.append(
                    "No flight and hotel combination fits the requested budget "
                    f"of {budget} {currency}; the cheapest available combination "
                    f"({cheapest[0]} {currency}) was selected instead of "
                    "exceeding the budget."
                )
    elif budget is not None and flights and hotels:
        notes.append(
            f"The requested budget of {budget} {currency} could not be enforced "
            "because the available prices are not all known and in that currency."
        )

    ordered_flights = _ordered(flights, chosen[0] if chosen else None, flight_scores)
    ordered_hotels = _ordered(hotels, chosen[1] if chosen else None, hotel_scores)[
        :MAX_HOTELS
    ]

    return TransportSelection(
        flights=ordered_flights,
        hotels=ordered_hotels,
        selected_flight=ordered_flights[0] if chosen is not None else None,
        selected_hotel=ordered_hotels[0] if chosen is not None else None,
        notes=notes,
    )


@dataclass(frozen=True)
class TransportCandidate:
    """A selectable flight + hotel combination offered to the Selection Agent.

    ``total``/``within_budget`` are ``None`` when the prices are not comparable
    (missing total or mixed currencies); incomparable amounts are never added.
    """

    id: str
    flight: FlightOption
    hotel: HotelOption
    total: Decimal | None
    currency: str
    within_budget: bool | None


def build_candidates(
    flights: list[FlightOption],
    hotels: list[HotelOption],
    request: TravelRequest,
    places: list[Place] | None = None,
    city_centre: tuple[float, float] | None = None,
    limit: int = MAX_CANDIDATES,
) -> list[TransportCandidate]:
    """Build the flight + hotel combinations offered to the Selection Agent.

    Only comparable pairs (both priced in the requested currency, with a hotel
    total) are eligible for a budgeted trip; because the budget is a hard
    ceiling, over-budget pairs are excluded. When nothing is comparable and no
    budget applies, pairs without a known total are offered so quality can still
    decide. Ordering is by descending quality, then lower total, then input
    order; at most ``limit`` candidates are returned with ids ``c0``..``cN``.
    """
    if not flights or not hotels:
        return []

    flight_scores = flight_quality_scores(flights)
    hotel_scores = hotel_quality_scores(hotels, request, places, city_centre)
    currency = request.currency
    budget = (
        Decimal(str(request.total_budget)) if request.total_budget is not None else None
    )

    comparable: list[tuple[float, Decimal, int, int]] = []
    incomparable: list[tuple[float, int, int]] = []
    for flight_index, flight in enumerate(flights):
        for hotel_index, hotel in enumerate(hotels):
            quality = flight_scores[flight_index] + hotel_scores[hotel_index]
            total = _comparable_total(flight, hotel, currency)
            if total is None:
                incomparable.append((quality, flight_index, hotel_index))
            else:
                comparable.append((quality, total, flight_index, hotel_index))

    within_budget: bool | None
    if budget is None:
        pool = comparable
        within_budget = None
    else:
        pool = [item for item in comparable if item[1] <= budget]
        within_budget = True
        if not pool:
            # Nothing fits the hard budget; the deterministic fallback handles it.
            return []

    if pool:
        pool.sort(key=lambda item: (-item[0], item[1], item[2], item[3]))
        return [
            TransportCandidate(
                id=f"c{index}",
                flight=flights[item[2]],
                hotel=hotels[item[3]],
                total=item[1],
                currency=currency,
                within_budget=within_budget,
            )
            for index, item in enumerate(pool[:limit])
        ]

    if budget is None:
        incomparable.sort(key=lambda item: (-item[0], item[1], item[2]))
        return [
            TransportCandidate(
                id=f"c{index}",
                flight=flights[flight_index],
                hotel=hotels[hotel_index],
                total=None,
                currency=currency,
                within_budget=None,
            )
            for index, (_, flight_index, hotel_index) in enumerate(incomparable[:limit])
        ]

    return []


def select_candidate(
    candidates: list[TransportCandidate],
    combination_id: str,
    request: TravelRequest,
) -> TransportCandidate | None:
    """Validate a Selection Agent's chosen id and enforce the budget ceiling.

    Returns the matching candidate, or ``None`` when the id is unknown or the
    combination's known total exceeds the requested budget. Prices and options
    always come from the Python candidate, never from the model.
    """
    budget = (
        Decimal(str(request.total_budget)) if request.total_budget is not None else None
    )
    for candidate in candidates:
        if candidate.id != combination_id:
            continue
        if budget is not None and (candidate.total is None or candidate.total > budget):
            return None
        return candidate
    return None
