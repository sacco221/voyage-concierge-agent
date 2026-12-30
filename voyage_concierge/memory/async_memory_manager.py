"""Asynchronous, non-blocking memory extraction and consolidation pipeline.

Offloads memory summarization, preference extraction, PII redaction, and
ADK MemoryService synchronization to background asyncio tasks so interactive
user turns never block on storage or consolidation latency.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any

from google.adk.memory import (
    BaseMemoryService,
    InMemoryMemoryService,
    VertexAiMemoryBankService,
)

from voyage_concierge.config import AppSettings
from voyage_concierge.memory.persistent_store import (
    PersistentPreferenceStore,
    get_default_preference_store,
)
from voyage_concierge.observability.logging import get_logger
from voyage_concierge.observability.pii_redactor import DEFAULT_PII_REDACTOR, PIIRedactor
from voyage_concierge.observability.tracing import trace_span

_LOGGER = get_logger("voyage_concierge.memory.async_manager")


def build_memory_service(settings: AppSettings | None = None) -> BaseMemoryService:
    """Build ADK MemoryService (VertexAiMemoryBankService in cloud, InMemory locally)."""
    cfg = settings or AppSettings.load()
    if cfg.use_vertex_ai and cfg.gcp_project_id and cfg.vertex_agent_engine_id:
        _LOGGER.info(
            "memory_service_initialized",
            backend="vertex_ai_memory_bank",
            location=cfg.gcp_location,
        )
        return VertexAiMemoryBankService(
            project=cfg.gcp_project_id,
            location=cfg.gcp_location,
            agent_engine_id=cfg.vertex_agent_engine_id,
        )
    _LOGGER.info("memory_service_initialized", backend="in_memory_memory_service")
    return InMemoryMemoryService()


@dataclass(frozen=True)
class MemoryConsolidationJob:
    """Unit of work queued for asynchronous background memory consolidation."""

    traveler_id: str
    session_id: str
    turn_text: str
    adk_session: Any | None = None


class AsyncMemoryConsolidationManager:
    """Non-blocking background worker for memory extraction and consolidation.

    Design guarantees:
    - `enqueue_turn(...)` returns immediately without awaiting storage or LLM latency.
    - All extracted facts pass through PIIRedactor before persistence.
    - Supports optional synchronization with ADK's BaseMemoryService (Memory Bank).
    """

    _PREFERENCE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
        ("hotel_style", re.compile(r"(?i)\b(ryokan|eco|boutique|family)\s+(?:hotel|lodge|stay|resort)s?\b")),
        ("dietary", re.compile(r"(?i)\b(vegetarian|vegan|gluten[- ]free|halal|kosher)\b")),
        ("pace", re.compile(r"(?i)\b(relaxed|slow[- ]paced|fast[- ]paced|packed)\s+(?:pace|itinerary|trip)\b")),
        ("budget", re.compile(r"(?i)budget\s+(?:is|under|of|around)?\s*\$?\s*(\d{3,5})")),
    )

    def __init__(
        self,
        *,
        store: PersistentPreferenceStore | None = None,
        memory_service: BaseMemoryService | None = None,
        redactor: PIIRedactor | None = None,
        simulated_consolidation_delay_s: float = 0.0,
    ) -> None:
        self._store = store or get_default_preference_store()
        self._memory_service = memory_service
        self._redactor = redactor or DEFAULT_PII_REDACTOR
        self._delay_s = simulated_consolidation_delay_s
        self._pending_tasks: set[asyncio.Task[dict[str, Any]]] = set()
        self._completed_count: int = 0

    @property
    def pending_count(self) -> int:
        """Number of background memory tasks currently in flight."""
        return len(self._pending_tasks)

    @property
    def completed_count(self) -> int:
        """Number of background memory consolidation tasks completed."""
        return self._completed_count

    def schedule_consolidation(
        self, job: MemoryConsolidationJob
    ) -> asyncio.Task[dict[str, Any]]:
        """Schedule memory extraction & persistence as a non-blocking asyncio background task."""
        task: asyncio.Task[dict[str, Any]] = asyncio.create_task(
            self._consolidate_job(job),
            name=f"memory_consolidate_{job.session_id}",
        )
        self._pending_tasks.add(task)
        task.add_done_callback(self._on_task_done)
        _LOGGER.info(
            "async_memory_job_scheduled",
            traveler_id=job.traveler_id,
            session_id=job.session_id,
            pending_jobs=len(self._pending_tasks),
        )
        return task

    def _on_task_done(self, task: asyncio.Task[dict[str, Any]]) -> None:
        self._pending_tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            _LOGGER.error(
                "async_memory_job_failed",
                error_type=type(exc).__name__,
                error_message=str(exc),
            )
            return
        self._completed_count += 1

    async def _consolidate_job(self, job: MemoryConsolidationJob) -> dict[str, Any]:
        """Execute PII-redacted memory extraction, consolidation, and persistence."""
        with trace_span(
            "memory.async_consolidate",
            attributes={
                "memory.traveler_id": job.traveler_id,
                "memory.session_id": job.session_id,
            },
        ):
            if self._delay_s > 0:
                await asyncio.sleep(self._delay_s)

            redaction = self._redactor.redact_text_with_report(job.turn_text)
            clean_text = redaction.redacted_text

            extracted_preferences: dict[str, str] = {}
            for category, pattern in self._PREFERENCE_PATTERNS:
                match = pattern.search(clean_text)
                if match:
                    extracted_preferences[category] = match.group(1).lower()

            # Persist extracted structured preferences in a worker thread to keep loop responsive.
            for category, value in extracted_preferences.items():
                await asyncio.to_thread(
                    self._store.upsert_preference,
                    traveler_id=job.traveler_id,
                    category=category,
                    preference_value=value,
                )

            summary = self._build_concise_summary(clean_text, extracted_preferences)
            stored_memory = await asyncio.to_thread(
                self._store.append_consolidated_memory,
                traveler_id=job.traveler_id,
                session_id=job.session_id,
                memory_type="declarative_preference" if extracted_preferences else "episodic_turn",
                summary_text=summary,
                source_provenance="async_background_consolidation",
            )

            if self._memory_service is not None and job.adk_session is not None:
                try:
                    await self._memory_service.add_session_to_memory(job.adk_session)
                except Exception as exc:
                    _LOGGER.warning(
                        "adk_memory_service_sync_skipped",
                        reason=type(exc).__name__,
                    )

            _LOGGER.info(
                "async_memory_job_completed",
                traveler_id=job.traveler_id,
                session_id=job.session_id,
                extracted_categories=sorted(extracted_preferences.keys()),
                pii_scrubbed=redaction.had_pii,
                memory_id=stored_memory["memory_id"],
            )
            return {
                "memory_id": stored_memory["memory_id"],
                "extracted_preferences": extracted_preferences,
                "pii_scrubbed": redaction.had_pii,
                "summary_text": summary,
            }

    @staticmethod
    def _build_concise_summary(
        clean_text: str, extracted_preferences: dict[str, str]
    ) -> str:
        snippet = " ".join(clean_text.split())[:240]
        if extracted_preferences:
            pref_summary = ", ".join(
                f"{k}={v}" for k, v in sorted(extracted_preferences.items())
            )
            return f"Preferences [{pref_summary}] | Turn excerpt: {snippet}"
        return f"Turn summary: {snippet}"

    async def flush(self, timeout_s: float = 5.0) -> None:
        """Await all in-flight background memory jobs before clean shutdown."""
        if not self._pending_tasks:
            return
        tasks = list(self._pending_tasks)
        await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), timeout=timeout_s)
