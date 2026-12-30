"""Observability utilities: PII redaction, structured JSON logging, and OTel tracing."""

from voyage_concierge.observability.logging import (
    configure_structured_logging,
    get_logger,
)
from voyage_concierge.observability.pii_redactor import (
    DEFAULT_PII_REDACTOR,
    PIIRedactor,
    RedactionReport,
)
from voyage_concierge.observability.tracing import (
    configure_tracing,
    get_in_memory_exporter,
    get_tracer,
    trace_span,
)

__all__ = [
    "DEFAULT_PII_REDACTOR",
    "PIIRedactor",
    "RedactionReport",
    "configure_structured_logging",
    "configure_tracing",
    "get_in_memory_exporter",
    "get_logger",
    "get_tracer",
    "trace_span",
]
