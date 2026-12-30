"""Active PII detection and redaction pipeline for logs, memory, and model I/O.

Supports deterministic local regex + Luhn scrubbing as well as optional
Google Cloud Sensitive Data Protection (Cloud DLP) API de-identification.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RedactionReport:
    """Summary of PII redactions performed on a payload."""

    redacted_text: str
    findings: dict[str, int]

    @property
    def had_pii(self) -> bool:
        """Return True if one or more PII patterns were scrubbed."""
        return bool(self.findings)


def _passes_luhn(digits: str) -> bool:
    """Validate candidate payment card numbers with the Luhn checksum."""
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


class PIIRedactor:
    """Scrubs sensitive traveler PII and credentials before logging or storage."""

    # Ordered from most specific secret/financial tokens to broader contact formats.
    _EMAIL_RE = re.compile(
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
    )
    _CARD_CANDIDATE_RE = re.compile(
        r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)"
    )
    _PASSPORT_CONTEXT_RE = re.compile(
        r"(?i)\b(passport(?:\s*(?:no|num|number|#))?\s*[:#=-]?\s*)([A-Z]{1,2}\d{6,9})\b"
    )
    _SSN_RE = re.compile(
        r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"
    )
    _PHONE_RE = re.compile(
        r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)|\d{2,4})[\s.-]\d{3,4}[\s.-]\d{4}(?!\w)"
    )
    _API_KEY_RE = re.compile(
        r"\b(?:AIza[0-9A-Za-z_-]{35}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,})\b"
    )
    _BEARER_RE = re.compile(
        r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{16,}"
    )

    _SENSITIVE_FIELD_NAMES = frozenset(
        {
            "passport",
            "passport_number",
            "credit_card",
            "card_number",
            "cvv",
            "ssn",
            "password",
            "api_key",
            "secret",
            "token",
            "authorization",
            "traveler_email",
            "phone_number",
        }
    )

    def __init__(
        self,
        *,
        use_cloud_dlp: bool | None = None,
        gcp_project_id: str | None = None,
    ) -> None:
        env_dlp = os.getenv("ENABLE_CLOUD_DLP", "false").lower() == "true"
        self.use_cloud_dlp = env_dlp if use_cloud_dlp is None else use_cloud_dlp
        self.gcp_project_id = gcp_project_id or os.getenv("GCP_PROJECT_ID", "")

    def _redact_with_cloud_dlp(self, text: str) -> str | None:
        """Invoke Google Cloud DLP deidentify_content when explicitly enabled."""
        if not self.use_cloud_dlp or not self.gcp_project_id:
            return None
        try:
            from google.cloud import dlp_v2  # type: ignore[import-untyped]
        except ImportError:
            return None

        try:
            client = dlp_v2.DlpServiceClient()
            parent = f"projects/{self.gcp_project_id}/locations/global"
            inspect_config = {
                "info_types": [
                    {"name": "EMAIL_ADDRESS"},
                    {"name": "PHONE_NUMBER"},
                    {"name": "CREDIT_CARD_NUMBER"},
                    {"name": "PASSPORT"},
                    {"name": "US_SOCIAL_SECURITY_NUMBER"},
                ]
            }
            deidentify_config = {
                "info_type_transformations": {
                    "transformations": [
                        {
                            "primitive_transformation": {
                                "replace_with_info_type_config": {}
                            }
                        }
                    ]
                }
            }
            response = client.deidentify_content(
                request={
                    "parent": parent,
                    "inspect_config": inspect_config,
                    "deidentify_config": deidentify_config,
                    "item": {"value": text},
                }
            )
            return str(response.item.value)
        except Exception:
            # Always fall back to deterministic local redaction rather than leaking PII.
            return None

    def redact_text_with_report(self, text: str) -> RedactionReport:
        """Scrub PII from text and return both the sanitized text and counts."""
        if not text:
            return RedactionReport(redacted_text=text, findings={})

        findings: dict[str, int] = {}
        scrubbed = text

        # 1. Optional Google Cloud DLP pass first.
        dlp_result = self._redact_with_cloud_dlp(scrubbed)
        if dlp_result is not None and dlp_result != scrubbed:
            findings["CLOUD_DLP_DEIDENTIFIED"] = 1
            scrubbed = dlp_result

        # 2. Always apply deterministic local redaction as defense in depth.
        def _count_sub(pattern: re.Pattern[str], repl: str, label: str, src: str) -> str:
            result, count = pattern.subn(repl, src)
            if count:
                findings[label] = findings.get(label, 0) + count
            return result

        scrubbed = _count_sub(self._API_KEY_RE, "[REDACTED_API_KEY]", "API_KEY", scrubbed)
        scrubbed = _count_sub(self._BEARER_RE, r"\1[REDACTED_TOKEN]", "BEARER_TOKEN", scrubbed)

        def _replace_card(match: re.Match[str]) -> str:
            raw = match.group(0)
            digits = re.sub(r"[^0-9]", "", raw)
            if _passes_luhn(digits):
                findings["CREDIT_CARD"] = findings.get("CREDIT_CARD", 0) + 1
                return "[REDACTED_CREDIT_CARD]"
            return raw

        scrubbed = self._CARD_CANDIDATE_RE.sub(_replace_card, scrubbed)
        scrubbed = _count_sub(
            self._PASSPORT_CONTEXT_RE,
            r"\1[REDACTED_PASSPORT]",
            "PASSPORT",
            scrubbed,
        )
        scrubbed = _count_sub(self._SSN_RE, "[REDACTED_GOV_ID]", "GOV_ID", scrubbed)
        scrubbed = _count_sub(self._EMAIL_RE, "[REDACTED_EMAIL]", "EMAIL", scrubbed)
        scrubbed = _count_sub(self._PHONE_RE, "[REDACTED_PHONE]", "PHONE", scrubbed)

        return RedactionReport(redacted_text=scrubbed, findings=findings)

    def redact_text(self, text: str) -> str:
        """Scrub PII from a single string."""
        return self.redact_text_with_report(text).redacted_text

    def redact_data(self, payload: Any) -> Any:
        """Recursively scrub PII from strings, mappings, lists, and tuples."""
        if isinstance(payload, str):
            return self.redact_text(payload)
        if isinstance(payload, dict):
            sanitized: dict[Any, Any] = {}
            for key, value in payload.items():
                key_lower = str(key).lower()
                if key_lower in self._SENSITIVE_FIELD_NAMES and value is not None:
                    sanitized[key] = f"[REDACTED_{key_lower.upper()}]"
                else:
                    sanitized[key] = self.redact_data(value)
            return sanitized
        if isinstance(payload, list):
            return [self.redact_data(item) for item in payload]
        if isinstance(payload, tuple):
            return tuple(self.redact_data(item) for item in payload)
        return payload


DEFAULT_PII_REDACTOR = PIIRedactor()
