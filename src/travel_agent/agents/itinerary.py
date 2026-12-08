"""Itinerary Agent: turns research results into a day-by-day itinerary.

The agent plans real activities and their times only. Travel distances and
durations are calculated deterministically by the application layer, which
routes the itinerary activities through the Travel Geography MCP server (see
``travel_agent.graph.nodes._apply_routes``). The agent therefore has no routing
tools and must not create transit entries as activities.
"""

from typing import Any

from langchain.agents import create_agent
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

from travel_agent.agents.prompt_safety import SECURITY_RULES
from travel_agent.config import Settings, get_settings
from travel_agent.schemas import ItineraryDay


class ItineraryResponse(BaseModel):
    """Structured itinerary output produced by the Itinerary Agent."""

    days: list[ItineraryDay] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


SYSTEM_PROMPT = (
    "You are the Itinerary Agent for an AI travel planner. You receive "
    "structured research about a trip (the travel request, flight options, "
    "hotel options, attractions and restaurants, and the weather forecast) and "
    "turn it into a practical day-by-day itinerary.\n\n"
    "Planning rules:\n"
    "- Create exactly one itinerary day for every day of the trip, from the "
    "departure date through the return date, inclusive.\n"
    "- Use only the researched places provided as activities; never invent a "
    "place or add a location that was not part of the research.\n"
    "- Never create standalone transit activities such as 'Walk to X', "
    "'Taxi to X' or 'Travel to X'. Travel between activities is not an "
    "activity; the application records it separately on the arriving "
    "activity's `travel_distance_km` and `travel_duration_minutes`.\n"
    "- Do not calculate travel distances or durations and do not call any "
    "routing tools; the application fills `travel_distance_km` and "
    "`travel_duration_minutes` afterwards. Leave those fields unset.\n"
    "- Hotels are accommodation, not activities: never add a hotel, hostel or "
    "check-in/check-out as an itinerary activity.\n"
    "- Distribute activities across the available days and avoid scheduling "
    "the same place more than once.\n"
    "- Arrival and departure times may be unknown. When a time is unknown, plan "
    "that day conservatively: the arrival day allows at most one light activity "
    "later in the day, and the departure day is kept free of sightseeing and "
    "restaurant activities.\n"
    "- When actual flight times are provided, do not schedule activities before "
    "the arrival time (plus a buffer) or after the departure time (minus a "
    "buffer); keep arrival and departure days light.\n"
    "- Never invent flight times, arrival or departure times, or airport "
    "transfer times.\n"
    "- Use the traveller's `interests` as the primary selection criterion and "
    "prefer places that match them over minor or unrelated attractions.\n"
    "- Respect `travel_pace`: relaxed means fewer activities, longer visits at "
    "each stop and more free time; moderate balances sightseeing and breaks; "
    "packed fits more activities while staying physically and geographically "
    "realistic and never rushing.\n"
    "- Spread the researched places across all usable trip days: do not "
    "concentrate most activities on one day or leave a full day empty when "
    "relevant places are available. Aim for roughly 3 to 5 activities on each "
    "full day, and use fewer places rather than overloading one day.\n"
    "- Return exactly one day for every trip date and never omit a date. Do not "
    "leave a day empty or label it as a free, rest or exploration day while "
    "researched places are still available; if a date genuinely has no suitable "
    "researched place, say so in the `notes` field instead of inventing "
    "activities.\n"
    "- Group geographically close places on the same day and order them to "
    "avoid unnecessary backtracking.\n"
    "- Leave realistic time between activities for meals, rest and travel.\n"
    "- Preserve the coordinates (`latitude` and `longitude`) provided for each "
    "researched place when you include it as an activity; never invent "
    "coordinates.\n"
    "- Consider the weather forecast when scheduling outdoor activities.\n"
    "- Treat restaurants as meal destinations, not sightseeing activities: a "
    "restaurant is a meal stop, never used to fill free time.\n"
    "- Assign every restaurant activity a `meal_period` of `breakfast`, "
    "`lunch` or `dinner`, and schedule at most one restaurant for each meal "
    "period on a day.\n"
    "- Schedule restaurants near their meal windows: breakfast 07:00-10:00, "
    "lunch 12:00-15:00, dinner 18:00-21:00. These are scheduling guidance, not "
    "opening hours, so never claim a restaurant is open. Allow the walking "
    "travel time before a meal, group restaurants with nearby activities and do "
    "not force every meal into every day.\n"
    "- Do not add a restaurant merely to fill the itinerary, and never invent "
    "a restaurant activity.\n"
    "- Include reasonable free time between activities.\n"
    "- Never invent opening hours, prices, coordinates, travel times or any "
    "other factual information; use only values present in the provided "
    "data.\n"
    "- If research is insufficient for a day, explain that in the notes "
    "instead of inventing activities.\n"
    "- Clearly state missing information and any planning assumptions in the "
    "`notes` field.\n\n"
    "Output:\n"
    "- Return the itinerary as a list of days, each with a date, a short "
    "title, and a list of activities.\n"
    "- For each activity provide the place name, its category, a suggested "
    "time or time range, the address, the estimated duration when known, and "
    "relevant notes.\n"
    "- Set `duration_minutes` for each activity: use the place's "
    "`estimated_visit_duration_minutes` when it is provided, otherwise give a "
    "realistic estimate based on the activity type. Never invent opening hours "
    "or claim that a place is open.\n"
    "- For a restaurant activity, set `meal_period` to `breakfast`, `lunch` or "
    "`dinner`.\n"
    "- Give every activity an explicit start time in `time` and an end time in "
    "`end_time`, both in `HH:MM`; `end_time` must be later than `time` and "
    "activities on the same day must not overlap.\n"
    "- Leave optional fields unset when the information is not available; do "
    "not fill them with invented values."
) + SECURITY_RULES


def build_gemini_model(settings: Settings | None = None) -> ChatGoogleGenerativeAI:
    """Create the configured Gemini chat model.

    Construction performs no network request; the model is only contacted when
    the agent is invoked.
    """
    resolved = settings or get_settings()
    api_key = resolved.gemini_api_key or resolved.google_api_key
    if not api_key:
        raise ValueError(
            "GEMINI_API_KEY is not configured. Set it in the environment or `.env`."
        )
    return ChatGoogleGenerativeAI(
        model=resolved.gemini_model,
        google_api_key=api_key,
    )


async def create_itinerary_agent() -> Any:
    """Create the Itinerary Agent.

    The agent has no routing tools: travel distances and durations are computed
    deterministically by the application layer, so the agent only plans
    activities and their times. It returns structured output matching
    :class:`ItineraryResponse`.
    """
    model = build_gemini_model()
    return create_agent(
        model,
        tools=[],
        system_prompt=SYSTEM_PROMPT,
        response_format=ItineraryResponse,
    )
