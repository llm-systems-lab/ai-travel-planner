"""Pydantic schemas for the Travel Planning Agent."""

import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

TravelPace = Literal["relaxed", "moderate", "packed"]
MealPeriod = Literal["breakfast", "lunch", "dinner"]
# Hotel presentation categories, derived deterministically from price and
# quality signals (never from the provider or the model).
HotelCategory = Literal["Budget", "Comfort", "Premium"]
# Single source of truth for the currency-code shape, shared by the domain
# models, the flight/hotel parsers and the MCP servers.
CURRENCY_CODE_PATTERN = r"^[A-Z]{3}$"
_CURRENCY_CODE_RE = re.compile(CURRENCY_CODE_PATTERN)
CurrencyCode = Annotated[str, Field(pattern=CURRENCY_CODE_PATTERN)]

# Google Travel currencies supported by SerpApi
# (https://serpapi.com/google-travel-currencies). A request currency must be one
# of these; an unsupported but well-formed code is rejected instead of being
# forwarded to the provider.
SUPPORTED_CURRENCIES: frozenset[str] = frozenset(
    {
        "ALL",
        "DZD",
        "ARS",
        "AMD",
        "AWG",
        "AUD",
        "AZN",
        "BSD",
        "BHD",
        "BYN",
        "BMD",
        "BAM",
        "BRL",
        "GBP",
        "BGN",
        "XPF",
        "CAD",
        "CLP",
        "CNY",
        "COP",
        "CRC",
        "CUP",
        "CZK",
        "DKK",
        "DOP",
        "EGP",
        "EUR",
        "GEL",
        "HKD",
        "HUF",
        "ISK",
        "INR",
        "IDR",
        "IRR",
        "ILS",
        "JMD",
        "JPY",
        "JOD",
        "KZT",
        "KWD",
        "LBP",
        "MKD",
        "MYR",
        "MXN",
        "MDL",
        "MAD",
        "TWD",
        "NZD",
        "NOK",
        "OMR",
        "PKR",
        "PAB",
        "PEN",
        "PHP",
        "PLN",
        "QAR",
        "RON",
        "RUB",
        "SAR",
        "RSD",
        "SGD",
        "ZAR",
        "KRW",
        "SEK",
        "CHF",
        "THB",
        "TRY",
        "USD",
        "UAH",
        "AED",
        "VND",
    }
)
# ``ALL`` (Albanian Lek) is listed by SerpApi but is not treated as a usable
# pricing currency for a monetary budget; it is handled separately.
NON_MONETARY_CURRENCIES: frozenset[str] = frozenset({"ALL"})

# Validation context used when loading a previously-persisted plan. The currency
# hardening applies to new requests only; stored rows must stay readable even if
# they carry a code the current allowlist no longer accepts.
STORED_PLAN_CONTEXT: dict[str, bool] = {"stored_plan": True}
# Coordinate bounds shared by the domain models and the MCP servers.
MIN_LATITUDE, MAX_LATITUDE = -90.0, 90.0
MIN_LONGITUDE, MAX_LONGITUDE = -180.0, 180.0
Latitude = Annotated[float, Field(ge=MIN_LATITUDE, le=MAX_LATITUDE)]
Longitude = Annotated[float, Field(ge=MIN_LONGITUDE, le=MAX_LONGITUDE)]
Rating = Annotated[float, Field(ge=0, le=5)]

# User-supplied text limits: generous for normal requests but bounded so a single
# field cannot inflate every LLM prompt or the stored plan.
MAX_LOCATION_LENGTH = 100
MAX_ADDITIONAL_NOTES_LENGTH = 2000
MAX_PREFERENCE_ITEMS = 20
MAX_PREFERENCE_ITEM_LENGTH = 60
MAX_TELEGRAM_CHAT_ID_LENGTH = 64

# A Telegram chat id is a numeric id (optionally negative for groups/channels)
# or an ``@username``; anything else is rejected before it can be a target.
TELEGRAM_CHAT_ID_PATTERN = r"^(?:-?[0-9]{1,20}|@[A-Za-z0-9_]{4,32})$"
_TELEGRAM_CHAT_ID_RE = re.compile(TELEGRAM_CHAT_ID_PATTERN)

MAX_TRIP_DAYS = 90


def normalize_currency_code(value: object) -> str | None:
    """Return an upper-case 3-letter currency code, or ``None``.

    Used wherever a currency code must be validated outside a Pydantic model
    (provider payloads, MCP tool arguments, price strings).
    """
    if not isinstance(value, str):
        return None
    code = value.strip().upper()
    return code if _CURRENCY_CODE_RE.fullmatch(code) else None


def supported_currency(value: object) -> str | None:
    """Return ``value`` as a supported Google Travel currency code, or ``None``.

    Single source of the "supported currency" rule, shared by request
    validation, provider-currency confirmation and flight parsing, so the accept
    rule (a normalised three-letter code in the supported set) cannot drift.
    """
    code = normalize_currency_code(value)
    return code if code in SUPPORTED_CURRENCIES else None


def is_valid_telegram_chat_id(value: object) -> bool:
    """Return whether ``value`` is a well-formed Telegram chat id or @username."""
    if not isinstance(value, str):
        return False
    return _TELEGRAM_CHAT_ID_RE.fullmatch(value.strip()) is not None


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
    currency: str = Field(default="EUR")
    interests: list[str] = Field(default_factory=list, max_length=MAX_PREFERENCE_ITEMS)
    travel_pace: TravelPace = "moderate"
    hotel_preferences: list[str] = Field(
        default_factory=list, max_length=MAX_PREFERENCE_ITEMS
    )
    transport_preferences: list[str] = Field(default_factory=list)
    additional_notes: str | None = Field(
        default=None, max_length=MAX_ADDITIONAL_NOTES_LENGTH
    )
    telegram_chat_id: str | None = Field(
        default=None, max_length=MAX_TELEGRAM_CHAT_ID_LENGTH
    )

    @field_validator("origin", "destination")
    @classmethod
    def _validate_location(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be empty or whitespace-only")
        if len(stripped) > MAX_LOCATION_LENGTH:
            raise ValueError(f"must be at most {MAX_LOCATION_LENGTH} characters")
        return stripped

    @field_validator("telegram_chat_id")
    @classmethod
    def _validate_telegram_chat_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            return None
        if not is_valid_telegram_chat_id(stripped):
            raise ValueError("must be a numeric chat id or an @username")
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
            if len(item) > MAX_PREFERENCE_ITEM_LENGTH:
                raise ValueError(
                    f"list items must be at most {MAX_PREFERENCE_ITEM_LENGTH} "
                    "characters"
                )
        return value

    @field_validator("currency")
    @classmethod
    def _validate_currency(cls, value: str, info: ValidationInfo) -> str:
        if info.context and info.context.get("stored_plan"):
            # Loading a stored plan: accept any well-formed code so a currency
            # that is no longer allowlisted can still be read.
            return normalize_currency_code(value) or value
        if not _CURRENCY_CODE_RE.fullmatch(value) or supported_currency(value) is None:
            raise ValueError("must be a supported Google Travel currency code")
        return value

    @model_validator(mode="after")
    def _validate_consistency(self, info: ValidationInfo) -> "TravelRequest":
        if self.origin.lower() == self.destination.lower():
            raise ValueError("origin and destination must be different")
        if self.return_date <= self.departure_date:
            raise ValueError("return_date must be later than departure_date")
        if (self.return_date - self.departure_date).days > MAX_TRIP_DAYS:
            raise ValueError(
                f"trips longer than {MAX_TRIP_DAYS} days are not supported"
            )
        if info.context and info.context.get("stored_plan"):
            return self
        if self.total_budget is not None and self.currency in NON_MONETARY_CURRENCIES:
            raise ValueError(
                f"currency {self.currency} is not usable for a monetary budget"
            )
        return self


class FlightSegment(BaseModel):
    """One leg of a flight direction (a single departure/arrival pair).

    Fields are optional so a segment with incomplete provider data is still
    preserved; consumers must tolerate missing values.
    """

    airline: str | None = None
    flight_number: str | None = None
    departure_airport: str | None = None
    arrival_airport: str | None = None
    departure_at: datetime | None = None
    arrival_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=0)


class FlightOption(BaseModel):
    """A normalized flight search result.

    The main fields describe the **outbound** direction. For round trips the
    optional ``return_*`` fields describe the return direction of the same
    itinerary; ``price``/``currency`` describe the whole itinerary once, not each
    segment. ``segments``/``return_segments`` expose the individual legs of each
    direction, in order, so intermediate connections can be shown.
    """

    airline: str
    flight_number: str | None = None
    departure_airport: str
    arrival_airport: str
    departure_at: datetime
    arrival_at: datetime
    duration_minutes: int = Field(ge=0)
    stops: int = Field(ge=0)
    price: Decimal = Field(ge=0)
    currency: CurrencyCode | None = None
    booking_url: str | None = None
    segments: list[FlightSegment] = Field(default_factory=list)
    return_airline: str | None = None
    return_flight_number: str | None = None
    return_departure_airport: str | None = None
    return_arrival_airport: str | None = None
    return_departure_at: datetime | None = None
    return_arrival_at: datetime | None = None
    return_duration_minutes: int | None = Field(default=None, ge=0)
    return_stops: int | None = Field(default=None, ge=0)
    return_segments: list[FlightSegment] = Field(default_factory=list)

    @property
    def has_return(self) -> bool:
        """Return True when return-direction details are present."""
        return (
            self.return_departure_at is not None
            or self.return_departure_airport is not None
            or self.return_arrival_airport is not None
        )


class HotelOption(BaseModel):
    """A normalized hotel search result."""

    name: str
    address: str | None = None
    rating: Rating | None = None
    review_count: int | None = Field(default=None, ge=0)
    hotel_class: int | None = Field(default=None, ge=0, le=5)
    price_total: Decimal | None = Field(default=None, ge=0)
    price_per_night: Decimal | None = Field(default=None, ge=0)
    currency: CurrencyCode | None = None
    check_in_date: date
    check_out_date: date
    amenities: list[str] = Field(default_factory=list)
    images: list[str] = Field(default_factory=list)
    website_url: str | None = None
    booking_url: str | None = None
    latitude: Latitude | None = None
    longitude: Longitude | None = None
    # Stable, content-derived identifier, assigned automatically when unset, so a
    # saved hotel can be referenced (and re-selected) without depending on its
    # position in the list.
    id: str = ""

    @model_validator(mode="after")
    def _assign_id(self) -> "HotelOption":
        if not self.id:
            object.__setattr__(self, "id", _hotel_identifier(self))
        return self


def _hotel_identifier(hotel: "HotelOption") -> str:
    """Return a deterministic id derived from the hotel's own content.

    A SHA-256 digest of the hotel's JSON fields (excluding ``id``), so equal
    hotels share an id and the value is stable across processes and reads.
    """
    payload = hotel.model_dump(mode="json", exclude={"id"})
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


class Place(BaseModel):
    """A normalized attraction or restaurant.

    ``category`` is the canonical category chosen from the categories Geoapify
    actually returned, and ``source_categories`` preserves that original list
    (when one was available) so the raw categorization is never lost.
    """

    name: str
    category: str
    address: str | None = None
    description: str | None = None
    latitude: Latitude
    longitude: Longitude
    rating: Rating | None = None
    website: str | None = None
    estimated_visit_duration_minutes: int | None = Field(default=None, ge=0)
    source_categories: list[str] | None = None
    coordinates_verified: bool = False
    place_id: str | None = None


class PlaceDetails(BaseModel):
    """On-demand place details from Geoapify's Place Details API.

    Every field is optional because only the fields Geoapify actually returned
    are set; the API omits the rest.
    """

    place_id: str
    name: str | None = None
    category: str | None = None
    address: str | None = None
    description: str | None = None
    latitude: Latitude | None = None
    longitude: Longitude | None = None
    rating: Rating | None = None
    website: str | None = None
    opening_hours: str | None = None
    phone: str | None = None
    email: str | None = None
    wikipedia: str | None = None


class CitySuggestion(BaseModel):
    """A single city autocomplete suggestion.

    Only the fields the frontend needs are exposed; Geoapify's raw payload is
    never passed through, and features missing any of these fields are dropped.
    """

    name: str
    country: str
    country_code: str
    latitude: Latitude
    longitude: Longitude


class DailyWeather(BaseModel):
    """A single day of forecast weather."""

    date: date
    condition: str | None = None
    icon_code: str | None = None
    weather_code: int | None = None
    temperature_max: float | None = None
    temperature_min: float | None = None
    precipitation_probability: float | None = Field(default=None, ge=0, le=100)
    precipitation_sum: float | None = Field(default=None, ge=0)
    precipitation_intensity: float | None = Field(default=None, ge=0)
    wind_speed_max: float | None = Field(default=None, ge=0)


class WeatherForecast(BaseModel):
    """Weather information for a destination."""

    latitude: Latitude
    longitude: Longitude
    timezone: str
    forecast_available: bool
    days: list[DailyWeather] = Field(default_factory=list)


class ItineraryActivity(BaseModel):
    """A single activity within a day of the itinerary."""

    time: str | None = None
    end_time: str | None = None
    name: str
    category: str
    meal_period: MealPeriod | None = None
    description: str | None = None
    location: str | None = None
    latitude: Latitude | None = None
    longitude: Longitude | None = None
    coordinates_verified: bool = False
    duration_minutes: int | None = Field(default=None, ge=0)
    travel_distance_km: float | None = Field(default=None, ge=0)
    travel_duration_minutes: int | None = Field(default=None, ge=0)
    estimated_cost: Decimal | None = Field(default=None, ge=0)
    currency: CurrencyCode | None = None


class ItineraryDay(BaseModel):
    """A single day of the trip itinerary."""

    date: date
    title: str
    activities: list[ItineraryActivity] = Field(default_factory=list)


class TravelPlan(BaseModel):
    """The complete normalized result of travel planning."""

    request: TravelRequest
    flight_options: list[FlightOption] = Field(default_factory=list)
    hotel_options: list[HotelOption] = Field(default_factory=list)
    # Every parsed hotel grouped into ``Budget``/``Comfort``/``Premium`` and
    # ranked by quality within each category. All three categories are present.
    # Each category is capped to a small display limit, so a category may show
    # fewer hotels than it has; the capped-out options remain in
    # ``hotel_options``, which holds every parsed hotel with the generation-time
    # selection first (over-budget, unpriced and different-currency hotels
    # included). Re-selecting a hotel updates ``selected_hotel`` only: it never
    # reorders ``hotel_options`` or rebuilds ``hotel_categories``.
    hotel_categories: dict[HotelCategory, list[HotelOption]] = Field(
        default_factory=dict
    )
    weather: WeatherForecast | None = None
    places: list[Place] = Field(default_factory=list)
    itinerary: list[ItineraryDay] = Field(default_factory=list)
    estimated_total_cost: Decimal | None = Field(default=None, ge=0)
    currency: CurrencyCode
    # The combination used for ``estimated_total_cost`` so the rendered cost
    # breakdown uses exactly the same options (never re-derived from the lists).
    selected_flight: FlightOption | None = None
    selected_hotel: HotelOption | None = None
    # The hotel the system recommended when the plan was generated (the Selection
    # Agent's choice, or the deterministic fallback). It stays fixed when the
    # user later re-selects a different hotel, so the "AI Recommended" badge never
    # follows the current ``selected_hotel``.
    ai_recommended_hotel: HotelOption | None = None
    notes: list[str] = Field(default_factory=list)


class TripSummary(BaseModel):
    """A persisted trip without the (potentially large) full plan.

    Carries the fields the history UI needs to render a card (travelers,
    estimated cost and the destination coordinates used for a map preview).
    ``id`` is set for every stored trip; it is ``None`` only for the immediate
    response of a plan that could not be persisted (no database configured).
    """

    id: UUID | None = None
    origin: str
    destination: str
    departure_date: date
    return_date: date
    created_at: datetime
    adults: int
    children_ages: list[int] = Field(default_factory=list)
    estimated_total_cost: Decimal | None = None
    currency: str
    destination_latitude: float | None = None
    destination_longitude: float | None = None


class TripRecord(TripSummary):
    """A persisted trip including its full generated plan."""

    plan: TravelPlan


class HotelSelectionRequest(BaseModel):
    """Body for selecting a hotel within a saved trip by its stable id."""

    hotel_id: str = Field(min_length=1, max_length=64)
