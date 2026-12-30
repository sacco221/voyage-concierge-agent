"""Strict Pydantic v2 JSON schemas for tool inputs, outputs, and errors.

All request schemas forbid extra undeclared fields to constrain LLM tool calls
and validate domain invariants before business logic executes.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ToolErrorResponse(BaseModel):
    """Guided error response instructing the LLM how to recover gracefully."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["error"] = "error"
    error_code: str = Field(
        description="Machine-readable error identifier (e.g., INVALID_AIRPORT_CODE)."
    )
    message: str = Field(
        description="Human-readable explanation of what failed."
    )
    recovery_instructions: str = Field(
        description="Actionable step-by-step instructions for the LLM to self-correct."
    )
    suggested_next_tool: str | None = Field(
        default=None,
        description="Optional next tool name to invoke for recovery.",
    )
    valid_examples: list[str] = Field(
        default_factory=list,
        description="Valid sample inputs the LLM can present to the traveler.",
    )


class FlightSearchRequest(BaseModel):
    """Validated input schema for searching synthetic available flights."""

    model_config = ConfigDict(extra="forbid")

    origin_airport: str = Field(
        min_length=3,
        max_length=3,
        description="3-letter IATA departure airport code (e.g., SFO, JFK, HND).",
    )
    destination_airport: str = Field(
        min_length=3,
        max_length=3,
        description="3-letter IATA arrival airport code (e.g., KIX, CDG, FCO, HNL).",
    )
    departure_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Outbound departure date in ISO 8601 format YYYY-MM-DD.",
    )
    cabin_class: Literal["economy", "premium_economy", "business"] = Field(
        default="economy",
        description="Requested airline cabin class.",
    )
    max_price_usd: float | None = Field(
        default=None,
        gt=0,
        le=25000,
        description="Optional maximum round-trip fare per traveler in USD.",
    )

    @field_validator("origin_airport", "destination_airport")
    @classmethod
    def _uppercase_iata(cls, value: str) -> str:
        if not value.isalpha():
            raise ValueError("Airport code must contain exactly 3 ASCII letters.")
        return value.upper()

    @field_validator("departure_date")
    @classmethod
    def _validate_iso_date(cls, value: str) -> str:
        date.fromisoformat(value)
        return value


class FlightOption(BaseModel):
    """Single flight itinerary option returned by search_available_flights."""

    model_config = ConfigDict(extra="forbid")

    flight_id: str
    airline: str
    origin_airport: str
    destination_airport: str
    departure_date: str
    cabin_class: Literal["economy", "premium_economy", "business"]
    duration_hours: float = Field(gt=0)
    stops: int = Field(ge=0)
    price_usd: float = Field(gt=0)
    refundable: bool


class FlightSearchResponse(BaseModel):
    """Structured output schema for search_available_flights."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    origin_airport: str
    destination_airport: str
    departure_date: str
    total_matches: int = Field(ge=0)
    flights: list[FlightOption]


class HotelSearchRequest(BaseModel):
    """Validated input schema for searching synthetic boutique hotels."""

    model_config = ConfigDict(extra="forbid")

    destination_city: str = Field(
        min_length=2,
        max_length=60,
        description="Destination city name (e.g., Kyoto, Paris, Rome, Honolulu).",
    )
    nights: int = Field(
        ge=1,
        le=30,
        description="Number of consecutive nights to stay (1-30).",
    )
    max_nightly_rate_usd: float | None = Field(
        default=None,
        gt=0,
        le=5000,
        description="Optional nightly budget cap in USD.",
    )
    preferred_style: Literal["any", "boutique", "ryokan", "eco", "family"] = Field(
        default="any",
        description="Optional accommodation style filter.",
    )


class HotelOption(BaseModel):
    """Single hotel option returned by search_boutique_hotels."""

    model_config = ConfigDict(extra="forbid")

    hotel_id: str
    name: str
    destination_city: str
    style: Literal["boutique", "ryokan", "eco", "family"]
    nightly_rate_usd: float = Field(gt=0)
    total_stay_usd: float = Field(gt=0)
    rating: float = Field(ge=1.0, le=5.0)
    free_cancellation: bool
    neighborhood: str


class HotelSearchResponse(BaseModel):
    """Structured output schema for search_boutique_hotels."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    destination_city: str
    nights: int
    total_matches: int = Field(ge=0)
    hotels: list[HotelOption]


class TravelAdvisoryRequest(BaseModel):
    """Validated input schema for looking up synthetic destination advisories."""

    model_config = ConfigDict(extra="forbid")

    destination_city: str = Field(
        min_length=2,
        max_length=60,
        description="Destination city name (e.g., Kyoto, Paris, Rome, Honolulu).",
    )


class TravelAdvisoryResponse(BaseModel):
    """Structured output schema for lookup_destination_travel_advisory."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    destination_city: str
    advisory_level: Literal["level_1_normal", "level_2_increased_caution"]
    visa_summary: str
    local_transit_tip: str
    seasonal_highlights: list[str]
    emergency_number: str


class BudgetBreakdownRequest(BaseModel):
    """Validated input schema for calculating total trip budget."""

    model_config = ConfigDict(extra="forbid")

    flight_price_usd: float = Field(ge=0, le=50000)
    hotel_total_usd: float = Field(ge=0, le=50000)
    nights: int = Field(ge=1, le=30)
    travelers: int = Field(default=1, ge=1, le=10)
    daily_dining_and_activities_usd: float = Field(default=120.0, ge=20, le=2000)
    target_budget_usd: float | None = Field(default=None, gt=0, le=100000)


class BudgetBreakdownResponse(BaseModel):
    """Structured output schema for calculate_trip_budget_breakdown."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    flight_subtotal_usd: float
    hotel_subtotal_usd: float
    dining_and_activities_usd: float
    taxes_and_fees_usd: float
    estimated_total_usd: float
    within_target_budget: bool | None
    budget_delta_usd: float | None
    requires_hitl_approval: bool


class BookingConfirmationRequest(BaseModel):
    """Validated input schema for confirming a synthetic travel reservation."""

    model_config = ConfigDict(extra="forbid")

    traveler_id: str = Field(
        min_length=2,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
        description="Opaque synthetic traveler identifier (never raw email/SSN).",
    )
    flight_id: str = Field(
        min_length=3,
        max_length=32,
        description="Selected synthetic flight_id from search_available_flights.",
    )
    hotel_id: str = Field(
        min_length=3,
        max_length=32,
        description="Selected synthetic hotel_id from search_boutique_hotels.",
    )
    nights: int = Field(ge=1, le=30, description="Number of hotel nights.")
    total_amount_usd: float = Field(
        gt=0,
        le=10000,
        description="Verified total reservation amount in USD.",
    )
    non_refundable: bool = Field(
        default=False,
        description="True if either flight or hotel is non-refundable.",
    )


class BookingConfirmationResponse(BaseModel):
    """Structured output schema for confirm_high_value_travel_booking."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["confirmed", "pending_human_approval", "cancelled_by_user"]
    booking_reference: str | None = None
    flight_id: str
    hotel_id: str
    total_amount_usd: float
    hitl_required: bool
    message: str


class TravelerPreferenceRequest(BaseModel):
    """Validated input schema for persisting a traveler preference."""

    model_config = ConfigDict(extra="forbid")

    traveler_id: str = Field(
        min_length=2,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    category: Literal["airline", "hotel_style", "dietary", "budget", "pace", "accessibility"]
    preference_value: str = Field(min_length=1, max_length=200)


class StructuredItineraryPlan(BaseModel):
    """Structured output schema constraining the Itinerary Architect agent."""

    model_config = ConfigDict(extra="forbid")

    trip_title: str
    destination_city: str
    recommended_flight_id: str
    recommended_hotel_id: str
    estimated_total_usd: float = Field(gt=0)
    day_by_day_highlights: list[str] = Field(min_length=1)
    hitl_booking_warning: str


def export_all_tool_json_schemas() -> dict[str, dict[str, object]]:
    """Export explicit JSON Schema definitions for every tool contract."""
    models = (
        FlightSearchRequest,
        FlightSearchResponse,
        HotelSearchRequest,
        HotelSearchResponse,
        TravelAdvisoryRequest,
        TravelAdvisoryResponse,
        BudgetBreakdownRequest,
        BudgetBreakdownResponse,
        BookingConfirmationRequest,
        BookingConfirmationResponse,
        TravelerPreferenceRequest,
        StructuredItineraryPlan,
        ToolErrorResponse,
    )
    return {model.__name__: model.model_json_schema() for model in models}
