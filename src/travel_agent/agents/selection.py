"""Selection Agent: picks the best flight + hotel combination for the trip.

The agent is a lightweight, tool-less model call. Python builds and filters the
candidate combinations first, and the agent only returns the chosen
``combination_id`` plus a short explanation; prices and options always come from
Python, so the model can never invent or modify them.
"""

from typing import Any

from langchain.agents import create_agent
from pydantic import BaseModel, Field

from travel_agent.agents.model import build_chat_model, tool_strategy
from travel_agent.agents.prompt_safety import SECURITY_RULES


class SelectionChoice(BaseModel):
    """Structured output of the Selection Agent."""

    combination_id: str = Field(
        description="The `id` of the chosen combination, copied from the list."
    )
    explanation: str = Field(
        description="One or two sentences explaining why this combination is best."
    )


SYSTEM_PROMPT = (
    "You are the Transport Selection Agent for an AI travel planner. You receive "
    "a trip request and a list of pre-validated flight + hotel combinations, each "
    "with a stable `id`. Choose the single best combination for the traveller and "
    "return its `id` and a short explanation.\n\n"
    "Rules:\n"
    "- Weigh quality, comfort, location and value for money. Do not simply pick "
    "the cheapest option: prefer better flights (fewer stops, shorter duration, "
    "better times) and better accommodation (higher rating, class and review "
    "count, closer to the city centre, matching the traveller's preferences) when "
    "they offer better value for the money.\n"
    "- Treat the trip budget as a preference rather than a fixed limit: prefer a "
    "within-budget combination, but choose an above-budget combination when it is "
    "clearly better value for the traveller, and explain that choice.\n"
    "- Return the `combination_id` of exactly one combination from the provided "
    "list. Never invent an id, a flight, a hotel or a price, and never modify the "
    "provided data.\n"
    "- Keep the explanation to one or two sentences."
) + SECURITY_RULES


def create_selection_agent() -> Any:
    """Create the tool-less Selection Agent returning :class:`SelectionChoice`.

    Reuses the shared OpenRouter configuration; construction performs no network
    request, the model is only contacted when the agent is invoked.
    """
    model = build_chat_model()
    return create_agent(
        model,
        tools=[],
        system_prompt=SYSTEM_PROMPT,
        response_format=tool_strategy(SelectionChoice),
    )
