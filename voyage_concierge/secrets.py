"""Secure secret resolution backed by Google Cloud Secret Manager.

Enforces zero hardcoded credentials and fail-closed behavior in production.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Protocol


class SecretNotFoundError(RuntimeError):
    """Raised when a required secret cannot be securely resolved."""


class SecretBackendProtocol(Protocol):
    """Protocol for pluggable secret backends (for production & testing)."""

    def access_secret_version(self, secret_name: str, version: str = "latest") -> str:
        """Retrieve a secret payload from the configured backend."""


_VALID_SECRET_ID = re.compile(r"^[A-Za-z0-9_-]{1,255}$")
_VALID_PROJECT_ID = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")


@dataclass(frozen=True)
class SecretResolutionResult:
    """Metadata-safe wrapper describing where a secret was resolved from."""

    secret_name: str
    source: str  # "gcp_secret_manager" | "environment" | "custom_backend"
    present: bool


class GCPSecretManagerBackend:
    """Google Cloud Secret Manager client adapter."""

    def __init__(self, project_id: str) -> None:
        if not _VALID_PROJECT_ID.match(project_id):
            raise ValueError("Invalid GCP project_id format for Secret Manager.")
        self._project_id = project_id

    def access_secret_version(self, secret_name: str, version: str = "latest") -> str:
        """Fetch a secret payload from Google Cloud Secret Manager."""
        if not _VALID_SECRET_ID.match(secret_name):
            raise ValueError("Invalid Secret Manager secret_name format.")
        if not re.match(r"^(latest|[0-9]+)$", version):
            raise ValueError("Invalid Secret Manager version format.")

        try:
            from google.cloud import secretmanager  # type: ignore[import-untyped]
        except ImportError as exc:
            raise SecretNotFoundError(
                "google-cloud-secret-manager is not installed. Install optional "
                "cloud dependencies to fetch secrets from Secret Manager."
            ) from exc

        client = secretmanager.SecretManagerServiceClient()
        resource_path = (
            f"projects/{self._project_id}/secrets/{secret_name}/versions/{version}"
        )
        response = client.access_secret_version(request={"name": resource_path})
        payload = response.payload.data.decode("utf-8").strip()
        if not payload:
            raise SecretNotFoundError(
                f"Secret '{secret_name}' resolved to an empty payload."
            )
        return payload


class SecretManagerClient:
    """Resolves application secrets with Secret Manager priority and fail-closed prod rules.

    Resolution order:
    1. Explicit injected backend (e.g., GCP Secret Manager in staging/prod or test double).
    2. GCP Secret Manager when GCP_PROJECT_ID is configured and not using a placeholder.
    3. Runtime environment variable fallback (allowed in local/test environments only
       unless allow_env_fallback=True).
    """

    _PLACEHOLDER_VALUES = frozenset(
        {
            "",
            "YOUR_GEMINI_API_KEY_HERE",
            "your-gcp-project-id",
            "REPLACE_ME",
            "changeme",
        }
    )

    def __init__(
        self,
        *,
        app_env: str | None = None,
        project_id: str | None = None,
        backend: SecretBackendProtocol | None = None,
    ) -> None:
        self.app_env = (app_env or os.getenv("APP_ENV", "local")).lower()
        raw_project = project_id if project_id is not None else os.getenv("GCP_PROJECT_ID", "")
        self.project_id = (
            raw_project.strip()
            if raw_project and raw_project.strip() not in self._PLACEHOLDER_VALUES
            else ""
        )
        self._backend: SecretBackendProtocol | None = backend
        if self._backend is None and self.project_id and self.app_env in {"staging", "production"}:
            self._backend = GCPSecretManagerBackend(self.project_id)

    def get_secret(
        self,
        *,
        secret_name: str,
        env_var: str,
        required: bool = True,
    ) -> str | None:
        """Resolve a secret without ever logging or persisting its value.

        Args:
            secret_name: Secret identifier in Google Cloud Secret Manager.
            env_var: Environment variable name for local development fallback.
            required: When True, fail closed by raising SecretNotFoundError if missing.

        Returns:
            The resolved secret string, or None when required=False and unavailable.
        """
        if not _VALID_SECRET_ID.match(secret_name):
            raise ValueError(f"Invalid secret_name '{secret_name}'.")

        # 1. Try Secret Manager / injected backend first.
        if self._backend is not None:
            try:
                value = self._backend.access_secret_version(secret_name)
                if value and value not in self._PLACEHOLDER_VALUES:
                    return value
            except Exception as exc:
                if self.app_env in {"staging", "production"}:
                    raise SecretNotFoundError(
                        f"Failed to retrieve required secret '{secret_name}' "
                        f"from Secret Manager in {self.app_env} mode."
                    ) from exc

        # 2. In production, refuse insecure local environment fallbacks.
        if self.app_env == "production":
            if required:
                raise SecretNotFoundError(
                    f"Secret '{secret_name}' must be provided via Google Cloud "
                    "Secret Manager in production."
                )
            return None

        # 3. Local/staging development fallback via environment variable.
        env_value = os.getenv(env_var, "").strip()
        if env_value and env_value not in self._PLACEHOLDER_VALUES:
            return env_value

        if required:
            raise SecretNotFoundError(
                f"Secret '{secret_name}' not found. Configure Secret Manager "
                f"or set environment variable '{env_var}' for local execution."
            )
        return None

    def check_secret_availability(
        self, *, secret_name: str, env_var: str
    ) -> SecretResolutionResult:
        """Inspect availability metadata without exposing secret values."""
        if self._backend is not None:
            try:
                val = self._backend.access_secret_version(secret_name)
                if val and val not in self._PLACEHOLDER_VALUES:
                    source = (
                        "gcp_secret_manager"
                        if isinstance(self._backend, GCPSecretManagerBackend)
                        else "custom_backend"
                    )
                    return SecretResolutionResult(secret_name, source, True)
            except Exception:
                pass

        env_value = os.getenv(env_var, "").strip()
        if self.app_env != "production" and env_value and env_value not in self._PLACEHOLDER_VALUES:
            return SecretResolutionResult(secret_name, "environment", True)

        return SecretResolutionResult(secret_name, "none", False)

    def get_gemini_api_key(self, *, required: bool = False) -> str | None:
        """Resolve the Gemini API key via Secret Manager or local env var."""
        secret_name = os.getenv(
            "GEMINI_API_KEY_SECRET_NAME", "voyage-concierge-gemini-api-key"
        )
        return self.get_secret(
            secret_name=secret_name,
            env_var="GOOGLE_API_KEY",
            required=required,
        )

    def get_session_db_url(self) -> str:
        """Resolve the persistent session database URL."""
        secret_name = os.getenv(
            "SESSION_DB_URL_SECRET_NAME", "voyage-concierge-session-db-url"
        )
        resolved = self.get_secret(
            secret_name=secret_name,
            env_var="SESSION_DB_URL",
            required=(self.app_env == "production"),
        )
        return resolved or "sqlite+aiosqlite:///./data/voyage_sessions.db"
