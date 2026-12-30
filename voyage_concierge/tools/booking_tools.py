"""High-stakes travel booking tool with explicit Human-in-the-Loop (HITL) hooks.

Uses ADK's native `tool_context.request_confirmation(...)` and `tool_confirmation`
state so bookings exceeding the USD threshold or marked non-refundable pause
execution until a human explicitly approves or rejects the reservation.
"""

from __future__ import annotations

import os
import secrets
from typing import Any

from google.adk.tools import FunctionTool, ToolContext
from pydantic import ValidationError

from voyage_concierge.schemas import (
    BookingConfirmationRequest,
    BookingConfirmationResponse,
    ToolErrorResponse,
)
from voyage_concierge.tools.catalog import find_flight_by_id, find_hotel_by_id


def _get_hitl_threshold_usd() -> float:
    return float(os.getenv("HITL_BOOKING_THRESHOLD_USD", "500.0"))


def _get_max_booking_usd() -> float:
    return float(os.getenv("MAX_SINGLE_BOOKING_USD", "10000.0"))


def requires_human_booking_approval(
    total_amount_usd: float,
    non_refundable: bool = False,
    **_kwargs: Any,
) -> bool:
    """Predicate used by ADK FunctionTool(require_confirmation=...) for HITL gating."""
    return non_refundable or total_amount_usd >= _get_hitl_threshold_usd()


def confirm_high_value_travel_booking(
    traveler_id: str,
    flight_id: str,
    hotel_id: str,
    nights: int,
    total_amount_usd: float,
    non_refundable: bool = False,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Finalize a synthetic flight + hotel reservation with Human-in-the-Loop confirmation.

    High-stakes bookings (total_amount_usd >= HITL threshold or non_refundable=True)
    explicitly pause and call `tool_context.request_confirmation(...)` so a human
    must review and approve the itemized charge before any booking reference is issued.

    Args:
        traveler_id: Opaque synthetic traveler identifier (alphanumeric, "_" or "-").
            Never pass raw email addresses, passport numbers, or payment cards.
        flight_id: Verified flight_id returned by `search_available_flights` (e.g., "VC-101").
        hotel_id: Verified hotel_id returned by `search_boutique_hotels` (e.g., "HTL-KYO-01").
        nights: Number of hotel nights (integer 1-30).
        total_amount_usd: Verified total reservation charge in USD (> 0 and <= 10000).
        non_refundable: True if either the selected flight or hotel is non-refundable.
        tool_context: ADK ToolContext automatically injected by the ADK runtime for
            HITL confirmation and session state tracking.

    Returns:
        A JSON-serializable dictionary conforming to BookingConfirmationResponse
        (`confirmed`, `pending_human_approval`, or `cancelled_by_user`), or
        ToolErrorResponse with guided recovery instructions when inputs fail validation.
    """
    try:
        req = BookingConfirmationRequest(
            traveler_id=traveler_id,
            flight_id=flight_id,
            hotel_id=hotel_id,
            nights=nights,
            total_amount_usd=total_amount_usd,
            non_refundable=non_refundable,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_BOOKING_REQUEST",
            message=f"Booking parameters failed schema validation: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Ensure traveler_id is an opaque ID (no PII), flight_id and hotel_id match "
                "prior search results, and total_amount_usd is between $1 and $10,000 USD."
            ),
            suggested_next_tool="calculate_trip_budget_breakdown",
            valid_examples=[
                "traveler_id='traveler_demo_01', flight_id='VC-101', hotel_id='HTL-KYO-01', nights=4, total_amount_usd=1958.0"
            ],
        ).model_dump()

    flight = find_flight_by_id(req.flight_id)
    if flight is None:
        return ToolErrorResponse(
            error_code="UNKNOWN_FLIGHT_ID",
            message=f"Flight ID '{req.flight_id}' was not found in verified inventory.",
            recovery_instructions=(
                "Call search_available_flights first and select a valid flight_id before booking."
            ),
            suggested_next_tool="search_available_flights",
            valid_examples=["VC-101", "VC-201", "VC-301", "VC-401"],
        ).model_dump()

    hotel = find_hotel_by_id(req.hotel_id)
    if hotel is None:
        return ToolErrorResponse(
            error_code="UNKNOWN_HOTEL_ID",
            message=f"Hotel ID '{req.hotel_id}' was not found in verified inventory.",
            recovery_instructions=(
                "Call search_boutique_hotels first and select a valid hotel_id before booking."
            ),
            suggested_next_tool="search_boutique_hotels",
            valid_examples=["HTL-KYO-01", "HTL-PAR-01", "HTL-ROM-01", "HTL-HNL-01"],
        ).model_dump()

    if req.total_amount_usd > _get_max_booking_usd():
        return ToolErrorResponse(
            error_code="BOOKING_POLICY_CAP_EXCEEDED",
            message=(
                f"Total amount ${req.total_amount_usd:.2f} exceeds the single-booking "
                f"policy limit of ${_get_max_booking_usd():.2f}."
            ),
            recovery_instructions=(
                "Do not split the booking to bypass policy. Ask the traveler to select a "
                "lower-cost itinerary or escalate to an authorized human travel specialist."
            ),
            suggested_next_tool="calculate_trip_budget_breakdown",
        ).model_dump()

    effective_non_refundable = (
        req.non_refundable
        or not bool(flight["refundable"])
        or not bool(hotel["free_cancellation"])
    )
    hitl_required = requires_human_booking_approval(
        total_amount_usd=req.total_amount_usd,
        non_refundable=effective_non_refundable,
    )

    # Explicit Human-in-the-Loop stop gate for high-value or non-refundable bookings.
    if hitl_required:
        confirmation = getattr(tool_context, "tool_confirmation", None)
        if confirmation is None:
            approval_payload = {
                "traveler_id": req.traveler_id,
                "flight_id": req.flight_id,
                "airline": flight["airline"],
                "hotel_id": req.hotel_id,
                "hotel_name": hotel["name"],
                "nights": req.nights,
                "total_amount_usd": req.total_amount_usd,
                "non_refundable": effective_non_refundable,
            }
            hint = (
                f"HUMAN APPROVAL REQUIRED: Confirm booking of flight {req.flight_id} "
                f"({flight['airline']}) + {req.nights} nights at {hotel['name']} "
                f"for ${req.total_amount_usd:.2f} USD "
                f"(non_refundable={effective_non_refundable})."
            )
            if tool_context is not None and hasattr(tool_context, "request_confirmation"):
                tool_context.request_confirmation(hint=hint, payload=approval_payload)
            return BookingConfirmationResponse(
                status="pending_human_approval",
                booking_reference=None,
                flight_id=req.flight_id,
                hotel_id=req.hotel_id,
                total_amount_usd=req.total_amount_usd,
                hitl_required=True,
                message=hint,
            ).model_dump()

        if not bool(getattr(confirmation, "confirmed", False)):
            return BookingConfirmationResponse(
                status="cancelled_by_user",
                booking_reference=None,
                flight_id=req.flight_id,
                hotel_id=req.hotel_id,
                total_amount_usd=req.total_amount_usd,
                hitl_required=True,
                message=(
                    "Booking cancelled because human confirmation was declined. "
                    "No charges were made."
                ),
            ).model_dump()

    booking_ref = f"VC-RES-{secrets.token_hex(4).upper()}"
    if tool_context is not None and hasattr(tool_context, "state"):
        tool_context.state["last_booking_reference"] = booking_ref
        tool_context.state["last_booking_amount_usd"] = req.total_amount_usd

    return BookingConfirmationResponse(
        status="confirmed",
        booking_reference=booking_ref,
        flight_id=req.flight_id,
        hotel_id=req.hotel_id,
        total_amount_usd=req.total_amount_usd,
        hitl_required=hitl_required,
        message=(
            f"Synthetic reservation {booking_ref} confirmed for flight {req.flight_id} "
            f"and {req.nights} nights at {hotel['name']} (${req.total_amount_usd:.2f} USD)."
        ),
    ).model_dump()


def build_hitl_booking_tool() -> FunctionTool:
    """Wrap confirm_high_value_travel_booking with ADK's native HITL FunctionTool."""
    return FunctionTool(
        confirm_high_value_travel_booking,
        require_confirmation=requires_human_booking_approval,
    )
