"""Structured JSON logging with OpenTelemetry trace correlation and PII scrubbing.

Replaces ad-hoc print() calls with Cloud Logging-compatible JSON records.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any

import structlog
from opentelemetry import trace

from voyage_concierge.observability.pii_redactor import DEFAULT_PII_REDACTOR, PIIRedactor


def _add_otel_trace_context(
    _logger: Any, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Attach active OpenTelemetry trace_id and span_id to every JSON log entry."""
    span = trace.get_current_span()
    span_ctx = span.get_span_context() if span is not None else None
    if span_ctx is not None and span_ctx.is_valid:
        event_dict["trace_id"] = format(span_ctx.trace_id, "032x")
        event_dict["span_id"] = format(span_ctx.span_id, "016x")
    else:
        event_dict.setdefault("trace_id", None)
        event_dict.setdefault("span_id", None)
    return event_dict


def _map_cloud_logging_severity(
    _logger: Any, method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Add Google Cloud Logging 'severity' field alongside standard level."""
    severity_map = {
        "debug": "DEBUG",
        "info": "INFO",
        "warning": "WARNING",
        "warn": "WARNING",
        "error": "ERROR",
        "critical": "CRITICAL",
        "exception": "ERROR",
    }
    event_dict["severity"] = severity_map.get(method_name.lower(), "INFO")
    return event_dict


def _make_pii_scrubbing_processor(redactor: PIIRedactor):
    """Build a structlog processor that actively scrubs PII from all log fields."""

    def _scrub_pii(
        _logger: Any, _method_name: str, event_dict: dict[str, Any]
    ) -> dict[str, Any]:
        return redactor.redact_data(event_dict)

    return _scrub_pii


def configure_structured_logging(
    *,
    level: str | None = None,
    redactor: PIIRedactor | None = None,
    stream: Any = None,
) -> None:
    """Configure structlog and stdlib logging to emit PII-scrubbed JSON lines."""
    log_level_name = (level or os.getenv("LOG_LEVEL", "INFO")).upper()
    log_level = getattr(logging, log_level_name, logging.INFO)
    active_redactor = redactor or DEFAULT_PII_REDACTOR

    logging.basicConfig(
        format="%(message)s",
        stream=stream or sys.stdout,
        level=log_level,
        force=True,
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            _map_cloud_logging_severity,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _add_otel_trace_context,
            _make_pii_scrubbing_processor(active_redactor),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(sort_keys=True),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        logger_factory=structlog.PrintLoggerFactory(file=stream or sys.stdout),
        cache_logger_on_first_use=False,
    )


class _DynamicStructuredLogger:
    """Proxy logger that always resolves the current structlog JSON configuration."""

    def __init__(self, component: str) -> None:
        self._component = component

    def _resolve(self) -> Any:
        return structlog.get_logger(self._component).bind(component=self._component)

    def debug(self, event: str, **kwargs: Any) -> Any:
        return self._resolve().debug(event, **kwargs)

    def info(self, event: str, **kwargs: Any) -> Any:
        return self._resolve().info(event, **kwargs)

    def warning(self, event: str, **kwargs: Any) -> Any:
        return self._resolve().warning(event, **kwargs)

    def error(self, event: str, **kwargs: Any) -> Any:
        return self._resolve().error(event, **kwargs)

    def critical(self, event: str, **kwargs: Any) -> Any:
        return self._resolve().critical(event, **kwargs)

    def exception(self, event: str, **kwargs: Any) -> Any:
        return self._resolve().exception(event, **kwargs)


def get_logger(name: str = "voyage_concierge") -> _DynamicStructuredLogger:
    """Return a structured JSON logger bound with component metadata."""
    return _DynamicStructuredLogger(name)


# Ensure JSON structured logging with PII redaction is active immediately upon import.
configure_structured_logging()
