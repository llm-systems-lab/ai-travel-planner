"""Deterministic combined flight + hotel selection for a trip budget.

Runs after both research agents and before itinerary generation. It pairs the
researched flights and hotels and prefers a within-budget combination, but the
budget is guidance rather than a hard filter: leaving budget unspent is never
penalised, and every parsed hotel is preserved (over-budget, unpriced and
other-currency included) so a more expensive option can still be offered and
chosen. No API or LLM calls.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from travel_agent.flights import flight_quality_scores
from travel_agent.hotels import (
    dedupe_hotels,
    hotel_quality_scores,
)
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


def _remaining_hotel_budget(
    flight: FlightOption | None, request: TravelRequest
) -> Decimal | None:
    """Budget left for accommodation after the selected round-trip flight.

    Returns ``None`` unless the calculation is reliable: a budget is set, a
    flight is selected, its price is in the requested currency, and (for a round
    trip) it is a complete round trip. One-way prices are never treated as a
    round trip's total, and amounts in other currencies are never subtracted.
    """
    if flight is None or request.total_budget is None:
        return None
    if flight.currency != request.currency:
        return None
    if request.return_date > request.departure_date and not flight.has_return:
        return None
    return Decimal(str(request.total_budget)) - flight.price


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
      combination exists, combinations at or below the budget are preferred and
      the highest overall quality among them wins (flight stops/duration plus
      hotel rating, class, reviews, location and preferences), tie-broken by
      lower total then original order.
    * The budget is not a hard filter: when nothing fits, the cheapest
      combination is chosen and a note explains the budget was not met. The
      caller may still present and, through the Selection Agent, choose an
      over-budget combination.
    * When a budget is set but prices are not all comparable (missing totals or
      mixed currencies), the budget is not enforced and a note says so; amounts
      are never added or compared across currencies.
    * Without a budget, the highest-quality combination is chosen.

    Every parsed hotel is preserved (duplicates collapsed to the cheapest copy),
    including over-budget, unpriced and different-currency hotels; none are
    dropped for exceeding the remaining budget. The chosen hotel leads the list,
    and the remaining hotels keep their order.
    """
    flights = list(flights)
    # Collapse duplicate provider records up front so the returned hotels and the
    # Selection Agent candidates refer to the same, cheapest copies.
    hotels = dedupe_hotels(list(hotels))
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

    chosen_flight_index = chosen[0] if chosen is not None else None
    chosen_hotel_index = chosen[1] if chosen is not None else None

    selected_flight = (
        flights[chosen_flight_index] if chosen_flight_index is not None else None
    )

    # Keep the deterministically chosen hotel first, and always include it so the
    # returned list and ``selected_hotel`` can never disagree. Every other hotel
    # is retained, whatever its price or currency.
    ordered_hotels = list(hotels)
    preferred = hotels[chosen_hotel_index] if chosen_hotel_index is not None else None
    if preferred is not None:
        rest = [hotel for hotel in ordered_hotels if hotel is not preferred]
        ordered_hotels = [preferred, *rest]

    remaining = _remaining_hotel_budget(selected_flight, request)
    if remaining is not None and not any(
        hotel.currency == currency
        and hotel.price_total is not None
        and hotel.price_total <= remaining
        for hotel in ordered_hotels
    ):
        notes.append(
            "No available accommodation fits the remaining budget of "
            f"{remaining} {currency} after the selected flight "
            f"({selected_flight.price} {currency}); the closest alternatives "
            "are shown, and the cheapest available hotel is used for the "
            "cost estimate."
        )

    return TransportSelection(
        flights=ordered_flights,
        hotels=ordered_hotels,
        selected_flight=ordered_flights[0] if chosen is not None else None,
        selected_hotel=(
            ordered_hotels[0] if chosen is not None and ordered_hotels else None
        ),
        notes=notes,
    )


@dataclass(frozen=True)
class TransportCandidate:
    """A selectable flight + hotel combination offered to the Selection Agent.

    ``total``/``within_budget`` are ``None`` when the prices are not comparable
    (missing total or mixed currencies); incomparable amounts are never added.
    ``within_budget`` is per candidate, so the agent can weigh a within-budget
    option against an over-budget one instead of the budget blocking either.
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

    Only pairs priced in the requested currency with a hotel total carry a
    comparable ``total``; they are offered regardless of whether they exceed the
    budget, each flagged with its own ``within_budget`` so the budget keeps
    guiding the choice without preventing a more expensive one. When no pair is
    comparable (or no budget applies), incomparable pairs are offered so quality
    can still decide. Ordering is within-budget first (when a budget is set),
    then descending quality, lower total, then input order; at most ``limit``
    candidates are returned with ids ``c0``..``cN``.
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

    if comparable:
        if budget is None:
            comparable.sort(key=lambda item: (-item[0], item[1], item[2], item[3]))
        else:
            # Within-budget combinations lead so the budget keeps guiding the
            # choice, but over-budget combinations are still offered (flagged).
            comparable.sort(
                key=lambda item: (
                    item[1] > budget,
                    -item[0],
                    item[1],
                    item[2],
                    item[3],
                )
            )
        return [
            TransportCandidate(
                id=f"c{index}",
                flight=flights[item[2]],
                hotel=hotels[item[3]],
                total=item[1],
                currency=currency,
                within_budget=(None if budget is None else item[1] <= budget),
            )
            for index, item in enumerate(comparable[:limit])
        ]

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


def select_candidate(
    candidates: list[TransportCandidate],
    combination_id: str,
    request: TravelRequest,
) -> TransportCandidate | None:
    """Validate a Selection Agent's chosen id.

    Returns the matching candidate, or ``None`` when the id is unknown. The
    budget is no longer a hard filter, so an over-budget combination is accepted
    (the caller reports the overrun); prices and options always come from the
    Python candidate, never from the model.
    """
    for candidate in candidates:
        if candidate.id == combination_id:
            return candidate
    return None
