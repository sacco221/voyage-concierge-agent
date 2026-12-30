"""Persistent session state and long-term traveler knowledge storage.

Provides:
1. ADK SessionService factory supporting DatabaseSessionService (SQLite/PostgreSQL)
   and VertexAiSessionService (Vertex AI Agent Engine).
2. SQLite-backed PersistentPreferenceStore using strictly parameterized SQL queries
   and active PII redaction before every write.
3. Optional Vertex AI Search / Discovery Engine retrieval adapter for enterprise scale.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from google.adk.sessions import (
    BaseSessionService,
    DatabaseSessionService,
    VertexAiSessionService,
)

from voyage_concierge.config import AppSettings
from voyage_concierge.observability.logging import get_logger
from voyage_concierge.observability.pii_redactor import DEFAULT_PII_REDACTOR, PIIRedactor

_LOGGER = get_logger("voyage_concierge.memory.persistent_store")


def _ensure_sqlite_parent_dir(db_url: str) -> None:
    """Create the parent directory for local file-backed SQLite database URLs."""
    for prefix in ("sqlite+aiosqlite:///", "sqlite:///"):
        if db_url.startswith(prefix):
            raw_path = db_url[len(prefix) :]
            if raw_path and raw_path != ":memory:":
                resolved = Path(raw_path).expanduser().resolve()
                resolved.parent.mkdir(parents=True, exist_ok=True)
            return


def build_session_service(settings: AppSettings | None = None) -> BaseSessionService:
    """Construct a persistent ADK SessionService for cross-turn conversation state.

    Uses VertexAiSessionService when Vertex AI Agent Engine is configured,
    otherwise connects ADK's DatabaseSessionService to a persistent SQL database
    (SQLite locally via aiosqlite, or Cloud SQL PostgreSQL in production).
    """
    cfg = settings or AppSettings.load()

    if cfg.use_vertex_ai and cfg.gcp_project_id and cfg.vertex_agent_engine_id:
        _LOGGER.info(
            "session_service_initialized",
            backend="vertex_ai_session_service",
            location=cfg.gcp_location,
        )
        return VertexAiSessionService(
            project=cfg.gcp_project_id,
            location=cfg.gcp_location,
            agent_engine_id=cfg.vertex_agent_engine_id,
        )

    _ensure_sqlite_parent_dir(cfg.session_db_url)
    _LOGGER.info(
        "session_service_initialized",
        backend="database_session_service",
        dialect=cfg.session_db_url.split("://", 1)[0],
    )
    return DatabaseSessionService(db_url=cfg.session_db_url)


class PersistentPreferenceStore:
    """SQLite-backed durable store for PII-scrubbed traveler preferences & summaries.

    All SQL statements use parameterized bindings to eliminate SQL injection risks.
    """

    def __init__(
        self,
        db_path: str | Path = "./data/voyage_memory.db",
        *,
        redactor: PIIRedactor | None = None,
    ) -> None:
        self._redactor = redactor or DEFAULT_PII_REDACTOR
        if str(db_path) == ":memory:":
            self._db_path_str = ":memory:"
            self._shared_conn: sqlite3.Connection | None = sqlite3.connect(
                ":memory:", check_same_thread=False
            )
        else:
            resolved = Path(db_path).expanduser().resolve()
            resolved.parent.mkdir(parents=True, exist_ok=True)
            self._db_path_str = str(resolved)
            self._shared_conn = None
        self._initialize_schema()

    def _connect(self) -> sqlite3.Connection:
        if self._shared_conn is not None:
            return self._shared_conn
        return sqlite3.connect(self._db_path_str)

    def _initialize_schema(self) -> None:
        conn = self._connect()
        try:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS traveler_preferences (
                        traveler_id TEXT NOT NULL,
                        category TEXT NOT NULL,
                        preference_value TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (traveler_id, category)
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS consolidated_memories (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        traveler_id TEXT NOT NULL,
                        session_id TEXT NOT NULL,
                        memory_type TEXT NOT NULL,
                        summary_text TEXT NOT NULL,
                        source_provenance TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_memories_traveler
                    ON consolidated_memories (traveler_id, created_at DESC)
                    """
                )
        finally:
            if self._shared_conn is None:
                conn.close()

    def upsert_preference(
        self, *, traveler_id: str, category: str, preference_value: str
    ) -> dict[str, Any]:
        """Scrub PII and upsert a traveler preference using parameterized SQL."""
        report = self._redactor.redact_text_with_report(preference_value)
        now = datetime.now(timezone.utc).isoformat()
        conn = self._connect()
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO traveler_preferences (
                        traveler_id, category, preference_value, updated_at
                    ) VALUES (?, ?, ?, ?)
                    ON CONFLICT(traveler_id, category)
                    DO UPDATE SET
                        preference_value = excluded.preference_value,
                        updated_at = excluded.updated_at
                    """,
                    (traveler_id, category, report.redacted_text, now),
                )
        finally:
            if self._shared_conn is None:
                conn.close()

        return {
            "traveler_id": traveler_id,
            "category": category,
            "preference_value": report.redacted_text,
            "pii_scrubbed": report.had_pii,
            "updated_at": now,
        }

    def get_preferences(self, traveler_id: str) -> dict[str, str]:
        """Fetch all persisted preferences for a traveler."""
        conn = self._connect()
        try:
            cursor = conn.execute(
                """
                SELECT category, preference_value
                FROM traveler_preferences
                WHERE traveler_id = ?
                ORDER BY category ASC
                """,
                (traveler_id,),
            )
            return {str(row[0]): str(row[1]) for row in cursor.fetchall()}
        finally:
            if self._shared_conn is None:
                conn.close()

    def append_consolidated_memory(
        self,
        *,
        traveler_id: str,
        session_id: str,
        memory_type: str,
        summary_text: str,
        source_provenance: str = "conversation_turn",
    ) -> dict[str, Any]:
        """Store a PII-redacted consolidated long-term memory entry."""
        report = self._redactor.redact_text_with_report(summary_text)
        now = datetime.now(timezone.utc).isoformat()
        conn = self._connect()
        try:
            with conn:
                cursor = conn.execute(
                    """
                    INSERT INTO consolidated_memories (
                        traveler_id,
                        session_id,
                        memory_type,
                        summary_text,
                        source_provenance,
                        created_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        traveler_id,
                        session_id,
                        memory_type,
                        report.redacted_text,
                        source_provenance,
                        now,
                    ),
                )
                memory_id = cursor.lastrowid
        finally:
            if self._shared_conn is None:
                conn.close()

        return {
            "memory_id": memory_id,
            "traveler_id": traveler_id,
            "session_id": session_id,
            "memory_type": memory_type,
            "summary_text": report.redacted_text,
            "pii_scrubbed": report.had_pii,
            "created_at": now,
        }

    def search_consolidated_memories(
        self, *, traveler_id: str, query: str = "", limit: int = 10
    ) -> list[dict[str, Any]]:
        """Retrieve relevant consolidated memories for a traveler."""
        bounded_limit = max(1, min(limit, 50))
        conn = self._connect()
        try:
            if query.strip():
                like_pattern = f"%{query.strip()}%"
                cursor = conn.execute(
                    """
                    SELECT id, session_id, memory_type, summary_text, source_provenance, created_at
                    FROM consolidated_memories
                    WHERE traveler_id = ? AND summary_text LIKE ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (traveler_id, like_pattern, bounded_limit),
                )
            else:
                cursor = conn.execute(
                    """
                    SELECT id, session_id, memory_type, summary_text, source_provenance, created_at
                    FROM consolidated_memories
                    WHERE traveler_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (traveler_id, bounded_limit),
                )
            rows = cursor.fetchall()
            return [
                {
                    "memory_id": row[0],
                    "session_id": row[1],
                    "memory_type": row[2],
                    "summary_text": row[3],
                    "source_provenance": row[4],
                    "created_at": row[5],
                }
                for row in rows
            ]
        finally:
            if self._shared_conn is None:
                conn.close()


class VertexAISearchKnowledgeStore:
    """Optional Vertex AI Search (Discovery Engine) retrieval connector for travel docs."""

    def __init__(
        self,
        *,
        project_id: str = "",
        location: str = "global",
        datastore_id: str = "",
    ) -> None:
        self.project_id = project_id or os.getenv("GCP_PROJECT_ID", "")
        self.location = location
        self.datastore_id = datastore_id or os.getenv("VERTEX_AI_SEARCH_DATASTORE_ID", "")

    @property
    def is_configured(self) -> bool:
        """Return True when Vertex AI Search credentials and datastore are configured."""
        return bool(self.project_id and self.datastore_id)

    def search_destination_guides(self, query: str, top_k: int = 3) -> list[dict[str, str]]:
        """Query Vertex AI Search when configured; returns empty list offline."""
        if not self.is_configured:
            return []
        try:
            from google.cloud import discoveryengine_v1 as discoveryengine  # type: ignore[import-untyped]
        except ImportError:
            return []

        client = discoveryengine.SearchServiceClient()
        serving_config = (
            f"projects/{self.project_id}/locations/{self.location}"
            f"/collections/default_collection/dataStores/{self.datastore_id}"
            "/servingConfigs/default_search"
        )
        request = discoveryengine.SearchRequest(
            serving_config=serving_config,
            query=query,
            page_size=max(1, min(top_k, 10)),
        )
        results: list[dict[str, str]] = []
        for item in client.search(request=request):
            doc = item.document
            results.append(
                {
                    "id": str(getattr(doc, "id", "")),
                    "title": str(getattr(doc, "name", "")),
                }
            )
        return results


_DEFAULT_STORE: PersistentPreferenceStore | None = None


def get_default_preference_store(
    db_path: str | Path | None = None,
) -> PersistentPreferenceStore:
    """Return a singleton PersistentPreferenceStore for default tool access."""
    global _DEFAULT_STORE
    if _DEFAULT_STORE is None or db_path is not None:
        resolved_path = db_path or os.getenv("MEMORY_DB_PATH", "./data/voyage_memory.db")
        _DEFAULT_STORE = PersistentPreferenceStore(db_path=resolved_path)
    return _DEFAULT_STORE
