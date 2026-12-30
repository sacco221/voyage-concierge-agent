"""Centralized runtime configuration resolved from environment and Secret Manager."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from voyage_concierge.secrets import SecretManagerClient


@dataclass(frozen=True)
class AppSettings:
    """Immutable application settings with secure defaults."""

    app_name: str = "voyage_concierge"
    app_env: str = field(default_factory=lambda: os.getenv("APP_ENV", "local").lower())
    gcp_project_id: str = field(default_factory=lambda: os.getenv("GCP_PROJECT_ID", ""))
    gcp_location: str = field(default_factory=lambda: os.getenv("GCP_LOCATION", "us-central1"))
    use_vertex_ai: bool = field(
        default_factory=lambda: os.getenv("USE_VERTEX_AI", "false").lower() == "true"
    )
    vertex_agent_engine_id: str = field(
        default_factory=lambda: os.getenv("VERTEX_AGENT_ENGINE_ID", "")
    )
    vertex_ai_search_datastore_id: str = field(
        default_factory=lambda: os.getenv("VERTEX_AI_SEARCH_DATASTORE_ID", "")
    )

    # Strategic model routing defaults (public Gemini GA models)
    fast_model_name: str = field(
        default_factory=lambda: os.getenv("FAST_MODEL_NAME", "gemini-2.5-flash")
    )
    reasoning_model_name: str = field(
        default_factory=lambda: os.getenv("REASONING_MODEL_NAME", "gemini-2.5-pro")
    )

    # Session & memory persistence
    session_db_url: str = field(
        default_factory=lambda: os.getenv(
            "SESSION_DB_URL", "sqlite+aiosqlite:///./data/voyage_sessions.db"
        )
    )
    memory_db_path: str = field(
        default_factory=lambda: os.getenv("MEMORY_DB_PATH", "./data/voyage_memory.db")
    )

    # Context compaction & caching settings
    compaction_interval: int = field(
        default_factory=lambda: int(os.getenv("COMPACTION_INTERVAL", "4"))
    )
    compaction_overlap_size: int = field(
        default_factory=lambda: int(os.getenv("COMPACTION_OVERLAP_SIZE", "1"))
    )
    compaction_token_threshold: int = field(
        default_factory=lambda: int(os.getenv("COMPACTION_TOKEN_THRESHOLD", "6000"))
    )
    max_history_invocations: int = field(
        default_factory=lambda: int(os.getenv("MAX_HISTORY_INVOCATIONS", "12"))
    )
    context_cache_ttl_seconds: int = field(
        default_factory=lambda: int(os.getenv("CONTEXT_CACHE_TTL_SECONDS", "1800"))
    )

    # Guardrails & Human-in-the-Loop thresholds
    hitl_booking_threshold_usd: float = field(
        default_factory=lambda: float(os.getenv("HITL_BOOKING_THRESHOLD_USD", "500.0"))
    )
    max_single_booking_usd: float = field(
        default_factory=lambda: float(os.getenv("MAX_SINGLE_BOOKING_USD", "10000.0"))
    )
    enable_model_armor: bool = field(
        default_factory=lambda: os.getenv("ENABLE_MODEL_ARMOR", "false").lower() == "true"
    )
    model_armor_template_id: str = field(
        default_factory=lambda: os.getenv("MODEL_ARMOR_TEMPLATE_ID", "")
    )
    enable_cloud_dlp: bool = field(
        default_factory=lambda: os.getenv("ENABLE_CLOUD_DLP", "false").lower() == "true"
    )

    # Observability
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    otel_service_name: str = field(
        default_factory=lambda: os.getenv("OTEL_SERVICE_NAME", "voyage-concierge-agent")
    )
    otel_exporter_mode: str = field(
        default_factory=lambda: os.getenv("OTEL_EXPORTER_MODE", "memory")
    )

    @classmethod
    def load(cls, secret_client: SecretManagerClient | None = None) -> "AppSettings":
        """Load runtime settings while resolving sensitive URLs via Secret Manager."""
        client = secret_client or SecretManagerClient()
        return cls(
            app_env=client.app_env,
            gcp_project_id=client.project_id,
            session_db_url=client.get_session_db_url(),
        )
