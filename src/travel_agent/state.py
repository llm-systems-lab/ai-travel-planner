"""Shared LangGraph state for the Travel Planner."""

import operator
from decimal import Decimal
from typing import Annotated, Literal, TypedDict

from travel_agent.schemas import (
    FlightOption,
    HotelOption,
    ItineraryDay,
    Place,
    TravelPlan,
    TravelRequest,
    WeatherForecast,
)

TravelStatus = Literal["pending", "searching", "planning", "completed", "failed"]


class TravelState(TypedDict):
    """Shared state passed between the Travel Planner graph nodes.

    Fields that can be updated by multiple nodes running in parallel use an
    ``operator.add`` reducer so their list values are accumulated instead of
    overwritten. Scalar and single-writer fields use the default overwrite
    behaviour.
    """

    request: TravelRequest
    flight_options: Annotated[list[FlightOption], operator.add]
    # Replaced (not accumulated) so the post-research ``rank_hotels`` node can
    # reorder the list without duplicating it.
    hotel_options: list[HotelOption]
    # The combined flight + hotel combination chosen by the post-research
    # selection step; used to lead the itinerary prompt and the final plan.
    selected_flight: FlightOption | None
    selected_hotel: HotelOption | None
    places: Annotated[list[Place], operator.add]
    weather: WeatherForecast | None
    itinerary: list[ItineraryDay]
    estimated_total_cost: Decimal | None
    notes: Annotated[list[str], operator.add]
    errors: Annotated[list[str], operator.add]
    final_plan: TravelPlan | None
    status: TravelStatus


def create_initial_state(request: TravelRequest) -> TravelState:
    """Build a fresh state for a new travel planning run."""
    return TravelState(
        request=request,
        flight_options=[],
        hotel_options=[],
        selected_flight=None,
        selected_hotel=None,
        places=[],
        weather=None,
        itinerary=[],
        estimated_total_cost=None,
        notes=[],
        errors=[],
        final_plan=None,
        status="pending",
    )
