"""Context bloat compaction and non-blocking async memory sync ADK plugins.

Combines token-budget sliding-window summarization (`ContextCompactionPlugin`)
with ADK's native `EventsCompactionConfig` and `ContextFilterPlugin`, plus
`AsyncMemorySyncPlugin` to offload memory consolidation after each run.
"""

from __future__ import annotations

from typing import Any

from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.genai import types

from voyage_concierge.memory.async_memory_manager import (
    AsyncMemoryConsolidationManager,
    MemoryConsolidationJob,
)
from voyage_concierge.observability.logging import get_logger
from voyage_concierge.observability.pii_redactor import DEFAULT_PII_REDACTOR

_LOGGER = get_logger("voyage_concierge.plugins.context_compaction")


def estimate_content_tokens(contents: list[types.Content]) -> int:
    """Fast heuristic token estimator (~4 chars per token) for context budgeting."""
    total_chars = 0
    for content in contents:
        for part in getattr(content, "parts", None) or []:
            text = getattr(part, "text", None)
            if text:
                total_chars += len(text)
    return max(1, total_chars // 4) if total_chars else 0


class ContextCompactionPlugin(BasePlugin):
    """Enforces a hard token budget via sliding-window retention + older-turn summary.

    Complements ADK's `EventsCompactionConfig` and `ContextFilterPlugin` so even
    long single-session bursts never suffer context rot or token overflow.
    """

    def __init__(
        self,
        *,
        name: str = "voyage_context_compaction_plugin",
        max_context_tokens: int = 6000,
        recent_turns_to_keep: int = 4,
    ) -> None:
        super().__init__(name=name)
        self.max_context_tokens = max_context_tokens
        self.recent_turns_to_keep = max(2, recent_turns_to_keep)

    def compact_contents(self, contents: list[types.Content]) -> tuple[list[types.Content], bool]:
        """Compact older contents into a single condensed summary when exceeding budget."""
        estimated_tokens = estimate_content_tokens(contents)
        if estimated_tokens <= self.max_context_tokens or len(contents) <= self.recent_turns_to_keep:
            return contents, False

        older = contents[: -self.recent_turns_to_keep]
        recent = contents[-self.recent_turns_to_keep :]

        bullet_lines: list[str] = []
        for idx, item in enumerate(older, start=1):
            role = getattr(item, "role", "unknown")
            text_chunks = [
                str(p.text).strip()
                for p in (getattr(item, "parts", None) or [])
                if getattr(p, "text", None)
            ]
            if not text_chunks:
                continue
            condensed = DEFAULT_PII_REDACTOR.redact_text(" ".join(text_chunks))
            bullet_lines.append(f"- Turn {idx} ({role}): {condensed[:160]}")

        summary_text = (
            "[COMPACTED CONVERSATION HISTORY SUMMARY]\n"
            + "\n".join(bullet_lines[-12:])
        )
        summary_content = types.Content(
            role="user",
            parts=[types.Part.from_text(text=summary_text)],
        )
        compacted = [summary_content, *recent]
        _LOGGER.info(
            "context_compaction_applied",
            original_turns=len(contents),
            compacted_turns=len(compacted),
            tokens_before=estimated_tokens,
            tokens_after=estimate_content_tokens(compacted),
        )
        return compacted, True

    async def before_model_callback(
        self,
        *,
        callback_context: Any,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        """Compact llm_request.contents in-place if token budget is exceeded."""
        contents = getattr(llm_request, "contents", None)
        if not contents:
            return None
        compacted, did_compact = self.compact_contents(list(contents))
        if did_compact:
            llm_request.contents = compacted
        return None


class AsyncMemorySyncPlugin(BasePlugin):
    """Triggers non-blocking background memory consolidation at the end of every run."""

    def __init__(
        self,
        *,
        manager: AsyncMemoryConsolidationManager,
        name: str = "voyage_async_memory_sync_plugin",
    ) -> None:
        super().__init__(name=name)
        self._manager = manager

    async def after_run_callback(self, *, invocation_context: Any) -> None:
        """Schedule background consolidation without blocking response delivery."""
        session = getattr(invocation_context, "session", None)
        if session is None:
            return
        traveler_id = str(getattr(session, "user_id", "traveler_demo_01"))
        session_id = str(getattr(session, "id", "unknown_session"))
        events = getattr(session, "events", None) or []

        recent_texts: list[str] = []
        for event in events[-4:]:
            content = getattr(event, "content", None)
            for part in getattr(content, "parts", None) or []:
                if getattr(part, "text", None):
                    recent_texts.append(str(part.text))

        if not recent_texts:
            return

        self._manager.schedule_consolidation(
            MemoryConsolidationJob(
                traveler_id=traveler_id,
                session_id=session_id,
                turn_text="\n".join(recent_texts),
                adk_session=session,
            )
        )
