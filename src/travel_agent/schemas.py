"""Pydantic schemas for the Travel Planning Agent."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

TravelPace = Literal["relaxed", "moderate", "packed"]


class TravelRequest(BaseModel):
    """A structured travel planning request.

    ``origin`` and ``destination`` are free-text city/country strings and the
    dates use ISO dates. Optional fields describe the travellers, budget and
    preferences; the defaults keep a minimal request valid.
    """

    origin: str
    destination: str
    departure_date: date
    return_date: date
    adults: int = Field(ge=1)

    children_ages: list[int] = Field(default_factory=list)
    total_budget: float | None = Field(default=None, gt=0)
    currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$")
    interests: list[str] = Field(default_factory=list)
    travel_pace: TravelPace = "moderate"
    hotel_preferences: list[str] = Field(default_factory=list)
    transport_preferences: list[str] = Field(default_factory=list)
    additional_notes: str | None = None

    @field_validator("origin", "destination")
    @classmethod
    def _validate_location(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be empty or whitespace-only")
        return stripped

    @field_validator("children_ages")
    @classmethod
    def _validate_children_ages(cls, value: list[int]) -> list[int]:
        for age in value:
            if not 0 <= age <= 17:
                raise ValueError("each child age must be between 0 and 17")
        return value

    @field_validator("interests", "hotel_preferences", "transport_preferences")
    @classmethod
    def _validate_string_items(cls, value: list[str]) -> list[str]:
        for item in value:
            if not item.strip():
                raise ValueError("list items must not be empty")
        return value

    @model_validator(mode="after")
    def _validate_consistency(self) -> "TravelRequest":
        if self.origin.lower() == self.destination.lower():
            raise ValueError("origin and destination must be different")
        if self.return_date <= self.departure_date:
            raise ValueError("return_date must be later than departure_date")
        return self
