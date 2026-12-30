"""Typed, schema-validated travel research and budget calculation tools.

Every tool features descriptive verb-noun naming, comprehensive docstrings,
strict Pydantic JSON schema validation, and guided error recovery payloads.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import ValidationError

from voyage_concierge.schemas import (
    BudgetBreakdownRequest,
    BudgetBreakdownResponse,
    FlightOption,
    FlightSearchRequest,
    FlightSearchResponse,
    HotelOption,
    HotelSearchRequest,
    HotelSearchResponse,
    ToolErrorResponse,
    TravelAdvisoryRequest,
    TravelAdvisoryResponse,
)
from voyage_concierge.tools.catalog import (
    SUPPORTED_CITIES,
    SUPPORTED_DESTINATIONS,
    SUPPORTED_ORIGINS,
    SYNTHETIC_ADVISORIES,
    SYNTHETIC_FLIGHTS,
    SYNTHETIC_HOTELS,
)

DEFAULT_HITL_THRESHOLD_USD = 500.0


def search_available_flights(
    origin_airport: str,
    destination_airport: str,
    departure_date: str,
    cabin_class: str = "economy",
    max_price_usd: float | None = None,
) -> dict[str, Any]:
    """Search synthetic round-trip flights between two airport hubs for a given date.

    Call this tool during trip research to fetch grounded flight IDs, durations,
    refundability policies, and round-trip fares in USD. Never invent flight IDs
    or prices without calling this tool first.

    Args:
        origin_airport: 3-letter IATA departure airport code (e.g., "SFO", "JFK", "HND").
        destination_airport: 3-letter IATA arrival airport code (e.g., "KIX", "CDG", "FCO", "HNL").
        departure_date: Outbound departure date in ISO 8601 format "YYYY-MM-DD".
            Must be today or a future date.
        cabin_class: Cabin class filter; one of "economy", "premium_economy", or "business".
            Defaults to "economy".
        max_price_usd: Optional upper bound on round-trip fare per traveler in USD
            (must be > 0 and <= 25000).

    Returns:
        A JSON-serializable dictionary conforming to FlightSearchResponse when matching
        flights are found, or ToolErrorResponse with actionable recovery instructions
        when inputs are invalid or no inventory matches.
    """
    try:
        req = FlightSearchRequest(
            origin_airport=origin_airport,
            destination_airport=destination_airport,
            departure_date=departure_date,
            cabin_class=cabin_class,  # type: ignore[arg-type]
            max_price_usd=max_price_usd,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_FLIGHT_SEARCH_ARGUMENTS",
            message=f"Flight search parameters failed schema validation: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Verify origin_airport and destination_airport are 3-letter IATA codes, "
                "departure_date uses YYYY-MM-DD, cabin_class is one of economy/premium_economy/business, "
                "and retry search_available_flights."
            ),
            suggested_next_tool="search_available_flights",
            valid_examples=[
                "origin_airport='SFO', destination_airport='KIX', departure_date='2027-04-10', cabin_class='economy'",
                "origin_airport='JFK', destination_airport='CDG', departure_date='2027-05-15', cabin_class='business'",
            ],
        ).model_dump()

    if date.fromisoformat(req.departure_date) < date.today():
        return ToolErrorResponse(
            error_code="PAST_DEPARTURE_DATE",
            message=f"Departure date '{req.departure_date}' is in the past.",
            recovery_instructions=(
                f"Ask the traveler for a departure date on or after {date.today().isoformat()}, "
                "then invoke search_available_flights again."
            ),
            suggested_next_tool="search_available_flights",
            valid_examples=[f"{date.today().year + 1}-04-15"],
        ).model_dump()

    if req.origin_airport == req.destination_airport:
        return ToolErrorResponse(
            error_code="IDENTICAL_ORIGIN_AND_DESTINATION",
            message="Origin and destination airport codes cannot be identical.",
            recovery_instructions=(
                "Clarify the traveler's intended destination airport and retry search_available_flights."
            ),
            suggested_next_tool="search_available_flights",
            valid_examples=[f"Supported destinations: {', '.join(SUPPORTED_DESTINATIONS)}"],
        ).model_dump()

    matches: list[FlightOption] = []
    for raw in SYNTHETIC_FLIGHTS:
        if (
            raw["origin_airport"] == req.origin_airport
            and raw["destination_airport"] == req.destination_airport
            and raw["cabin_class"] == req.cabin_class
        ):
            if req.max_price_usd is not None and raw["price_usd"] > req.max_price_usd:
                continue
            matches.append(
                FlightOption(
                    departure_date=req.departure_date,
                    **raw,
                )
            )

    if not matches:
        return ToolErrorResponse(
            error_code="NO_FLIGHTS_FOUND",
            message=(
                f"No {req.cabin_class} flights found from {req.origin_airport} "
                f"to {req.destination_airport} matching your fare cap."
            ),
            recovery_instructions=(
                "Either relax max_price_usd, try cabin_class='economy', or offer one of the "
                "supported synthetic routes before retrying search_available_flights."
            ),
            suggested_next_tool="search_available_flights",
            valid_examples=[
                f"Origins: {', '.join(SUPPORTED_ORIGINS)}",
                f"Destinations: {', '.join(SUPPORTED_DESTINATIONS)}",
            ],
        ).model_dump()

    return FlightSearchResponse(
        origin_airport=req.origin_airport,
        destination_airport=req.destination_airport,
        departure_date=req.departure_date,
        total_matches=len(matches),
        flights=matches,
    ).model_dump()


def search_boutique_hotels(
    destination_city: str,
    nights: int,
    max_nightly_rate_usd: float | None = None,
    preferred_style: str = "any",
) -> dict[str, Any]:
    """Search synthetic boutique, ryokan, eco, and family hotels in a destination city.

    Call this tool during destination research to retrieve verified hotel IDs,
    nightly rates, computed total stay costs, neighborhoods, and cancellation rules.

    Args:
        destination_city: Name of the destination city (e.g., "Kyoto", "Paris", "Rome", "Honolulu").
        nights: Total number of consecutive nights to book (integer from 1 to 30).
        max_nightly_rate_usd: Optional nightly budget limit in USD (> 0 and <= 5000).
        preferred_style: Accommodation style preference; one of "any", "boutique",
            "ryokan", "eco", or "family". Defaults to "any".

    Returns:
        A JSON-serializable dictionary conforming to HotelSearchResponse on success,
        or ToolErrorResponse with actionable recovery steps if validation fails or no
        properties match the filter criteria.
    """
    try:
        req = HotelSearchRequest(
            destination_city=destination_city,
            nights=nights,
            max_nightly_rate_usd=max_nightly_rate_usd,
            preferred_style=preferred_style,  # type: ignore[arg-type]
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_HOTEL_SEARCH_ARGUMENTS",
            message=f"Hotel search arguments failed schema validation: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Ensure nights is between 1 and 30, preferred_style is one of "
                "any/boutique/ryokan/eco/family, and retry search_boutique_hotels."
            ),
            suggested_next_tool="search_boutique_hotels",
            valid_examples=[
                "destination_city='Kyoto', nights=4, preferred_style='ryokan'",
                "destination_city='Paris', nights=3, max_nightly_rate_usd=280",
            ],
        ).model_dump()

    city_lower = req.destination_city.strip().lower()
    matches: list[HotelOption] = []
    for raw in SYNTHETIC_HOTELS:
        if raw["destination_city"].lower() != city_lower:
            continue
        if req.preferred_style != "any" and raw["style"] != req.preferred_style:
            continue
        if (
            req.max_nightly_rate_usd is not None
            and raw["nightly_rate_usd"] > req.max_nightly_rate_usd
        ):
            continue
        matches.append(
            HotelOption(
                total_stay_usd=round(raw["nightly_rate_usd"] * req.nights, 2),
                **raw,
            )
        )

    if not matches:
        return ToolErrorResponse(
            error_code="NO_HOTELS_FOUND",
            message=(
                f"No hotels matched city='{req.destination_city}', "
                f"style='{req.preferred_style}', max_nightly_rate_usd={req.max_nightly_rate_usd}."
            ),
            recovery_instructions=(
                "Retry search_boutique_hotels with preferred_style='any' or a higher "
                "max_nightly_rate_usd, or suggest one of the supported destination cities."
            ),
            suggested_next_tool="search_boutique_hotels",
            valid_examples=[f"Supported cities: {', '.join(SUPPORTED_CITIES)}"],
        ).model_dump()

    return HotelSearchResponse(
        destination_city=matches[0].destination_city,
        nights=req.nights,
        total_matches=len(matches),
        hotels=matches,
    ).model_dump()


def lookup_destination_travel_advisory(destination_city: str) -> dict[str, Any]:
    """Retrieve synthetic visa, local transit, safety advisory, and seasonal highlight notes.

    Call this tool alongside hotel search so the Itinerary Architect can ground
    recommendations in realistic entry requirements and seasonal timing tips.

    Args:
        destination_city: Destination city name (e.g., "Kyoto", "Paris", "Rome", "Honolulu").

    Returns:
        A JSON-serializable dictionary conforming to TravelAdvisoryResponse, or
        ToolErrorResponse listing supported cities if the destination is unknown.
    """
    try:
        req = TravelAdvisoryRequest(destination_city=destination_city)
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_ADVISORY_REQUEST",
            message=f"Advisory request failed validation: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Pass a valid city name (2-60 characters) and retry lookup_destination_travel_advisory."
            ),
            suggested_next_tool="lookup_destination_travel_advisory",
            valid_examples=list(SUPPORTED_CITIES),
        ).model_dump()

    record = SYNTHETIC_ADVISORIES.get(req.destination_city.strip().lower())
    if record is None:
        return ToolErrorResponse(
            error_code="UNSUPPORTED_DESTINATION_CITY",
            message=f"No synthetic travel advisory is available for '{req.destination_city}'.",
            recovery_instructions=(
                "Inform the traveler of our supported destination hubs and ask which "
                "city they would like to explore next."
            ),
            suggested_next_tool="lookup_destination_travel_advisory",
            valid_examples=list(SUPPORTED_CITIES),
        ).model_dump()

    return TravelAdvisoryResponse(**record).model_dump()


def calculate_trip_budget_breakdown(
    flight_price_usd: float,
    hotel_total_usd: float,
    nights: int,
    travelers: int = 1,
    daily_dining_and_activities_usd: float = 120.0,
    target_budget_usd: float | None = None,
) -> dict[str, Any]:
    """Compute a deterministic itemized trip budget, estimated taxes, and HITL requirement.

    Always call this tool rather than doing mental arithmetic in the LLM so totals,
    budget deltas, and Human-in-the-Loop approval flags are guaranteed accurate.

    Args:
        flight_price_usd: Per-traveler round-trip flight price in USD (>= 0).
        hotel_total_usd: Total hotel stay cost for all nights in USD (>= 0).
        nights: Number of hotel nights (1-30).
        travelers: Number of travelers sharing the itinerary (1-10). Defaults to 1.
        daily_dining_and_activities_usd: Per-traveler daily estimate for meals and
            activities in USD (20-2000). Defaults to 120.0.
        target_budget_usd: Optional overall trip budget cap in USD for delta calculation.

    Returns:
        A JSON-serializable dictionary conforming to BudgetBreakdownResponse with
        itemized subtotals and `requires_hitl_approval`, or ToolErrorResponse on
        invalid numerical parameters.
    """
    try:
        req = BudgetBreakdownRequest(
            flight_price_usd=flight_price_usd,
            hotel_total_usd=hotel_total_usd,
            nights=nights,
            travelers=travelers,
            daily_dining_and_activities_usd=daily_dining_and_activities_usd,
            target_budget_usd=target_budget_usd,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_BUDGET_PARAMETERS",
            message=f"Budget calculation arguments failed validation: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Verify all costs are non-negative numbers, nights is 1-30, travelers is 1-10, "
                "and retry calculate_trip_budget_breakdown."
            ),
            suggested_next_tool="calculate_trip_budget_breakdown",
            valid_examples=[
                "flight_price_usd=820, hotel_total_usd=960, nights=4, travelers=1, target_budget_usd=2500"
            ],
        ).model_dump()

    flight_subtotal = round(req.flight_price_usd * req.travelers, 2)
    hotel_subtotal = round(req.hotel_total_usd, 2)
    dining_subtotal = round(
        req.daily_dining_and_activities_usd * req.nights * req.travelers, 2
    )
    # Apply a synthetic 10% local occupancy & airport tax estimate on flight + hotel.
    taxes_and_fees = round((flight_subtotal + hotel_subtotal) * 0.10, 2)
    estimated_total = round(
        flight_subtotal + hotel_subtotal + dining_subtotal + taxes_and_fees, 2
    )

    within_budget: bool | None = None
    budget_delta: float | None = None
    if req.target_budget_usd is not None:
        budget_delta = round(req.target_budget_usd - estimated_total, 2)
        within_budget = budget_delta >= 0

    booking_charge = round(flight_subtotal + hotel_subtotal + taxes_and_fees, 2)

    return BudgetBreakdownResponse(
        flight_subtotal_usd=flight_subtotal,
        hotel_subtotal_usd=hotel_subtotal,
        dining_and_activities_usd=dining_subtotal,
        taxes_and_fees_usd=taxes_and_fees,
        estimated_total_usd=estimated_total,
        within_target_budget=within_budget,
        budget_delta_usd=budget_delta,
        requires_hitl_approval=booking_charge >= DEFAULT_HITL_THRESHOLD_USD,
    ).model_dump()
