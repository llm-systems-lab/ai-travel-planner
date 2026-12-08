"""Tests for the Itinerary Agent (mocked; no OpenRouter or MCP calls)."""

from typing import Any

import pytest
from langchain.agents.structured_output import ToolStrategy

from travel_agent.agents import itinerary
from travel_agent.agents.itinerary import (
    SYSTEM_PROMPT,
    ItineraryResponse,
    create_itinerary_agent,
)
from travel_agent.schemas import ItineraryDay


def test_itinerary_response_uses_tool_strategy() -> None:
    strategy = itinerary.tool_strategy(ItineraryResponse)

    assert isinstance(strategy, ToolStrategy)
    assert strategy.schema is ItineraryResponse


def test_system_prompt_forbids_transit_activities() -> None:
    for phrase in ("Walk to", "Taxi to", "Travel to"):
        assert phrase in SYSTEM_PROMPT
    assert "travel_distance_km" in SYSTEM_PROMPT
    assert "travel_duration_minutes" in SYSTEM_PROMPT


def test_system_prompt_does_not_reference_routing_tools() -> None:
    assert "get_distance_matrix" not in SYSTEM_PROMPT
    assert "get_directions" not in SYSTEM_PROMPT


def test_system_prompt_requires_researched_places_and_coordinates() -> None:
    lowered = SYSTEM_PROMPT.lower()
    assert "only the researched places" in lowered
    assert "coordinates" in lowered


def test_system_prompt_covers_meal_scheduling() -> None:
    lowered = SYSTEM_PROMPT.lower()
    assert "meal_period" in lowered
    assert "breakfast" in lowered
    assert "at most one restaurant" in lowered
    assert "restaurant is a meal stop" in lowered


def test_system_prompt_covers_pace_distribution_and_durations() -> None:
    lowered = SYSTEM_PROMPT.lower()
    assert "relaxed" in lowered
    assert "moderate" in lowered
    assert "packed" in lowered
    assert "spread the researched places" in lowered
    assert "duration_minutes" in lowered
    assert "estimated_visit_duration_minutes" in lowered


def test_system_prompt_uses_packed_travel_pace() -> None:
    assert "packed" in SYSTEM_PROMPT
    assert "fast allows" not in SYSTEM_PROMPT


def test_system_prompt_covers_unknown_flight_times() -> None:
    lowered = SYSTEM_PROMPT.lower()
    assert "may be unknown" in lowered
    assert "at most one light activity" in lowered
    assert "kept free" in lowered
    assert "airport transfer times" in lowered


def test_system_prompt_requires_full_date_coverage() -> None:
    lowered = SYSTEM_PROMPT.lower()
    assert "exactly one day for every trip date" in lowered
    assert "never omit a date" in lowered
    assert "free, rest or exploration day" in lowered


def test_itinerary_response_model_shape() -> None:
    response = ItineraryResponse(
        days=[ItineraryDay(date="2026-12-15", title="Arrival")]
    )

    assert response.notes == []
    assert response.days[0].activities == []


@pytest.mark.asyncio
async def test_create_itinerary_agent_has_no_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}
    sentinel_model = object()
    sentinel_agent = object()

    def fake_create_agent(
        model: Any,
        tools: Any = None,
        *,
        system_prompt: Any = None,
        response_format: Any = None,
    ) -> Any:
        captured["model"] = model
        captured["tools"] = tools
        captured["system_prompt"] = system_prompt
        captured["response_format"] = response_format
        return sentinel_agent

    monkeypatch.setattr(itinerary, "build_chat_model", lambda: sentinel_model)
    monkeypatch.setattr(itinerary, "create_agent", fake_create_agent)

    agent = await create_itinerary_agent()

    assert agent is sentinel_agent
    assert captured["model"] is sentinel_model
    assert captured["tools"] == []
    assert captured["system_prompt"] == SYSTEM_PROMPT
    assert isinstance(captured["response_format"], ToolStrategy)
    assert captured["response_format"].schema is ItineraryResponse
