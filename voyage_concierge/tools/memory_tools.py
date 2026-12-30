"""Traveler preference tools backed by a PII-scrubbed persistent SQLite store."""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext
from pydantic import ValidationError

from voyage_concierge.memory.persistent_store import (
    PersistentPreferenceStore,
    get_default_preference_store,
)
from voyage_concierge.schemas import ToolErrorResponse, TravelerPreferenceRequest


def persist_traveler_profile_preference(
    traveler_id: str,
    category: str,
    preference_value: str,
    tool_context: ToolContext | None = None,
    store: PersistentPreferenceStore | None = None,
) -> dict[str, Any]:
    """Persist a durable, PII-scrubbed traveler preference across sessions.

    Use this tool when a traveler states an enduring preference such as preferred
    hotel style ("eco", "ryokan"), dietary restriction ("vegetarian"), or pace
    ("relaxed"). Sensitive PII is automatically redacted before storage.

    Args:
        traveler_id: Opaque synthetic traveler identifier (alphanumeric, "_" or "-").
        category: Preference category; one of "airline", "hotel_style", "dietary",
            "budget", "pace", or "accessibility".
        preference_value: Concise preference text (1-200 characters, no raw PII).
        tool_context: Optional ADK ToolContext used to mirror safe preference keys
            into current session state.
        store: Optional injected PersistentPreferenceStore (defaults to app store).

    Returns:
        A JSON-serializable confirmation dictionary containing the sanitized stored
        value, or ToolErrorResponse with recovery instructions on invalid inputs.
    """
    try:
        req = TravelerPreferenceRequest(
            traveler_id=traveler_id,
            category=category,  # type: ignore[arg-type]
            preference_value=preference_value,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_PREFERENCE_INPUT",
            message=f"Preference payload failed schema validation: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Use an opaque traveler_id and a supported category "
                "(airline, hotel_style, dietary, budget, pace, accessibility), "
                "then retry persist_traveler_profile_preference."
            ),
            suggested_next_tool="persist_traveler_profile_preference",
            valid_examples=[
                "traveler_id='traveler_demo_01', category='hotel_style', preference_value='eco'",
                "traveler_id='traveler_demo_01', category='dietary', preference_value='vegetarian'",
            ],
        ).model_dump()

    active_store = store or get_default_preference_store()
    stored = active_store.upsert_preference(
        traveler_id=req.traveler_id,
        category=req.category,
        preference_value=req.preference_value,
    )

    if tool_context is not None and hasattr(tool_context, "state"):
        tool_context.state[f"user:pref_{req.category}"] = stored["preference_value"]

    return {
        "status": "ok",
        "traveler_id": stored["traveler_id"],
        "category": stored["category"],
        "stored_value": stored["preference_value"],
        "pii_scrubbed": stored["pii_scrubbed"],
    }


def retrieve_traveler_profile_preferences(
    traveler_id: str,
    store: PersistentPreferenceStore | None = None,
) -> dict[str, Any]:
    """Retrieve all persisted long-term preferences for a synthetic traveler ID.

    Call this tool at the start of a planning conversation to personalize flight,
    hotel, dining, and budget recommendations across turns and sessions.

    Args:
        traveler_id: Opaque synthetic traveler identifier (alphanumeric, "_" or "-").
        store: Optional injected PersistentPreferenceStore (defaults to app store).

    Returns:
        A JSON-serializable dictionary with `preferences` mapping category -> value,
        or ToolErrorResponse if traveler_id format is invalid.
    """
    if not traveler_id or not all(ch.isalnum() or ch in "_-" for ch in traveler_id):
        return ToolErrorResponse(
            error_code="INVALID_TRAVELER_ID",
            message="traveler_id must contain only alphanumeric characters, underscores, or hyphens.",
            recovery_instructions=(
                "Pass a clean synthetic traveler_id (never an email address) and retry "
                "retrieve_traveler_profile_preferences."
            ),
            suggested_next_tool="retrieve_traveler_profile_preferences",
            valid_examples=["traveler_demo_01"],
        ).model_dump()

    active_store = store or get_default_preference_store()
    prefs = active_store.get_preferences(traveler_id)
    return {
        "status": "ok",
        "traveler_id": traveler_id,
        "preference_count": len(prefs),
        "preferences": prefs,
    }
