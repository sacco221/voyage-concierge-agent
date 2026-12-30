"""Category 2 tests: System constitutions, compaction, persistent DB, async memory."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest
from google.adk.models.llm_request import LlmRequest
from google.adk.sessions import DatabaseSessionService
from google.genai import types

from voyage_concierge.agent import build_app
from voyage_concierge.config import AppSettings
from voyage_concierge.memory import (
    AsyncMemoryConsolidationManager,
    MemoryConsolidationJob,
    PersistentPreferenceStore,
    build_session_service,
)
from voyage_concierge.plugins import ContextCompactionPlugin
from voyage_concierge.prompts import (
    BOOKING_CONCIERGE_CONSTITUTION,
    COORDINATOR_CONSTITUTION,
    GLOBAL_AGENT_CONSTITUTION,
    ITINERARY_ARCHITECT_CONSTITUTION,
)


def test_robust_system_constitutions_contain_required_sections() -> None:
    """System prompts must define persona, constraints, and HITL/PII laws."""
    assert "PRIVACY & PII PROTECTION" in GLOBAL_AGENT_CONSTITUTION
    assert "HUMAN-IN-THE-LOOP" in GLOBAL_AGENT_CONSTITUTION
    assert "<persona>" in COORDINATOR_CONSTITUTION
    assert "<behavioral_constitution>" in COORDINATOR_CONSTITUTION
    assert "<refusal_and_escalation_policy>" in COORDINATOR_CONSTITUTION
    assert "calculate_trip_budget_breakdown" in ITINERARY_ARCHITECT_CONSTITUTION
    assert "confirm_high_value_travel_booking" in BOOKING_CONCIERGE_CONSTITUTION


@pytest.mark.asyncio
async def test_history_compaction_config_and_sliding_window_plugin() -> None:
    """App configures ADK EventsCompactionConfig and plugin compacts oversized histories."""
    adk_app = build_app()
    assert adk_app.events_compaction_config is not None
    assert adk_app.events_compaction_config.compaction_interval >= 1
    assert adk_app.context_cache_config is not None

    plugin = ContextCompactionPlugin(max_context_tokens=100, recent_turns_to_keep=2)
    long_contents = [
        types.Content(
            role="user" if i % 2 == 0 else "model",
            parts=[types.Part.from_text(text=f"Turn {i}: " + ("Kyoto travel details " * 15))],
        )
        for i in range(8)
    ]
    llm_request = LlmRequest(contents=long_contents)
    await plugin.before_model_callback(callback_context=None, llm_request=llm_request)

    assert len(llm_request.contents) == 3  # 1 compacted summary + 2 recent turns
    summary_text = llm_request.contents[0].parts[0].text
    assert "[COMPACTED CONVERSATION HISTORY SUMMARY]" in summary_text


@pytest.mark.asyncio
async def test_persistent_database_session_service_and_preference_store(
    tmp_path: Path,
) -> None:
    """Session state and preferences persist to SQLite on disk across instances."""
    session_db = tmp_path / "sessions.db"
    settings = AppSettings(
        session_db_url=f"sqlite+aiosqlite:///{session_db}",
        memory_db_path=str(tmp_path / "memory.db"),
    )
    session_service = build_session_service(settings)
    assert isinstance(session_service, DatabaseSessionService)

    created = await session_service.create_session(
        app_name="voyage_concierge",
        user_id="traveler_db_01",
        session_id="sess_persist_01",
        state={"preferred_city": "Kyoto"},
    )
    fetched = await session_service.get_session(
        app_name="voyage_concierge",
        user_id="traveler_db_01",
        session_id=created.id,
    )
    assert fetched is not None
    assert fetched.state["preferred_city"] == "Kyoto"
    await session_service.close()

    # Verify persistent parameterized SQLite store survives reconnection and scrubs PII.
    memory_db = tmp_path / "memory.db"
    store_writer = PersistentPreferenceStore(memory_db)
    result = store_writer.upsert_preference(
        traveler_id="traveler_db_01",
        category="dietary",
        preference_value="Vegetarian, reach me at alice@example.com",
    )
    assert result["pii_scrubbed"] is True
    assert "alice@example.com" not in result["preference_value"]
    assert "[REDACTED_EMAIL]" in result["preference_value"]

    store_reader = PersistentPreferenceStore(memory_db)
    prefs = store_reader.get_preferences("traveler_db_01")
    assert prefs["dietary"] == result["preference_value"]


@pytest.mark.asyncio
async def test_async_memory_consolidation_is_non_blocking(tmp_path: Path) -> None:
    """Scheduling slow memory consolidation must return immediately without UI blocking."""
    store = PersistentPreferenceStore(tmp_path / "async_mem.db")
    manager = AsyncMemoryConsolidationManager(
        store=store,
        simulated_consolidation_delay_s=0.15,
    )

    started = time.perf_counter()
    task = manager.schedule_consolidation(
        MemoryConsolidationJob(
            traveler_id="traveler_async_01",
            session_id="sess_async_01",
            turn_text=(
                "I always prefer an eco hotel and vegetarian meals with a relaxed pace. "
                "My contact is traveler@example.org and passport AB7654321."
            ),
        )
    )
    schedule_elapsed = time.perf_counter() - started
    assert schedule_elapsed < 0.05, "Foreground scheduling must not block on consolidation"
    assert not task.done()

    await manager.flush(timeout_s=2.0)
    assert manager.completed_count == 1

    prefs = store.get_preferences("traveler_async_01")
    assert prefs["hotel_style"] == "eco"
    assert prefs["dietary"] == "vegetarian"
    assert prefs["pace"] == "relaxed"

    memories = store.search_consolidated_memories(traveler_id="traveler_async_01")
    assert len(memories) == 1
    assert "traveler@example.org" not in memories[0]["summary_text"]
    assert "AB7654321" not in memories[0]["summary_text"]
