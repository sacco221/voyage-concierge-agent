"""Category 1 tests: Tool docstrings, descriptive naming, JSON schemas, guided errors."""

from __future__ import annotations

import inspect

import pytest
from pydantic import ValidationError

from voyage_concierge.schemas import (
    BookingConfirmationRequest,
    FlightSearchRequest,
    export_all_tool_json_schemas,
)
from voyage_concierge.tools import (
    calculate_trip_budget_breakdown,
    confirm_high_value_travel_booking,
    lookup_destination_travel_advisory,
    persist_traveler_profile_preference,
    retrieve_traveler_profile_preferences,
    search_available_flights,
    search_boutique_hotels,
)

ALL_TOOLS = (
    search_available_flights,
    search_boutique_hotels,
    lookup_destination_travel_advisory,
    calculate_trip_budget_breakdown,
    confirm_high_value_travel_booking,
    persist_traveler_profile_preference,
    retrieve_traveler_profile_preferences,
)


def test_all_tools_have_comprehensive_docstrings_and_descriptive_names() -> None:
    """Every tool must have specific verb-noun naming and parameter docstrings."""
    generic_names = {"get_data", "update_db", "run_query", "do_action", "helper"}
    for fn in ALL_TOOLS:
        assert fn.__name__ not in generic_names
        assert "_" in fn.__name__, f"Tool name '{fn.__name__}' should be descriptive snake_case"
        doc = inspect.getdoc(fn) or ""
        assert len(doc) >= 120, f"Tool '{fn.__name__}' needs a comprehensive docstring"
        assert "Args:" in doc and "Returns:" in doc
        for param_name in inspect.signature(fn).parameters:
            assert param_name in doc, f"Parameter '{param_name}' undocumented in {fn.__name__}"


def test_explicit_pydantic_json_schemas_forbid_extra_fields() -> None:
    """Explicit JSON schemas must be exportable and reject unknown fields."""
    schemas = export_all_tool_json_schemas()
    assert "FlightSearchRequest" in schemas
    assert "BookingConfirmationRequest" in schemas
    assert schemas["FlightSearchRequest"].get("additionalProperties") is False

    with pytest.raises(ValidationError):
        FlightSearchRequest(
            origin_airport="SFO",
            destination_airport="KIX",
            departure_date="2027-04-10",
            unexpected_field="malicious",  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        BookingConfirmationRequest(
            traveler_id="user@example.com",  # Raw email rejected by pattern
            flight_id="VC-101",
            hotel_id="HTL-KYO-01",
            nights=3,
            total_amount_usd=1200.0,
        )


def test_guided_error_handling_returns_recovery_instructions() -> None:
    """Tools must return structured recovery guidance instead of crashing."""
    past_res = search_available_flights("SFO", "KIX", "2020-01-01")
    assert past_res["status"] == "error"
    assert past_res["error_code"] == "PAST_DEPARTURE_DATE"
    assert "YYYY-MM-DD" in past_res["recovery_instructions"] or "20" in past_res["recovery_instructions"]

    bad_iata = search_available_flights("INVALID", "KIX", "2027-04-10")
    assert bad_iata["status"] == "error"
    assert bad_iata["error_code"] == "INVALID_FLIGHT_SEARCH_ARGUMENTS"
    assert bad_iata["suggested_next_tool"] == "search_available_flights"

    unknown_city = lookup_destination_travel_advisory("Atlantis")
    assert unknown_city["status"] == "error"
    assert unknown_city["error_code"] == "UNSUPPORTED_DESTINATION_CITY"
    assert "Kyoto" in unknown_city["valid_examples"]


def test_happy_path_research_and_budget_tools() -> None:
    """Grounded tools return schema-valid responses and accurate deterministic totals."""
    flights = search_available_flights("SFO", "KIX", "2027-04-10", "economy")
    assert flights["status"] == "ok"
    assert flights["total_matches"] == 1
    assert flights["flights"][0]["flight_id"] == "VC-101"

    hotels = search_boutique_hotels("Kyoto", nights=4, preferred_style="ryokan")
    assert hotels["status"] == "ok"
    assert hotels["hotels"][0]["total_stay_usd"] == 960.0

    budget = calculate_trip_budget_breakdown(
        flight_price_usd=820.0,
        hotel_total_usd=960.0,
        nights=4,
        travelers=1,
        target_budget_usd=2600.0,
    )
    assert budget["status"] == "ok"
    assert budget["estimated_total_usd"] == 2438.0
    assert budget["within_target_budget"] is True
    assert budget["requires_hitl_approval"] is True
