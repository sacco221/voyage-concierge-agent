"""OpenTelemetry distributed tracing setup for end-to-end agent observability.

Links user requests, multi-agent turns, model invocations, tool executions,
and async memory consolidation into a single distributed trace tree.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any, Iterator

from opentelemetry import trace
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from voyage_concierge.observability.pii_redactor import DEFAULT_PII_REDACTOR

_TRACER_INITIALIZED = False
_IN_MEMORY_EXPORTER: InMemorySpanExporter | None = None


def configure_tracing(
    *,
    service_name: str | None = None,
    exporter_mode: str | None = None,
    custom_exporter: SpanExporter | None = None,
) -> tuple[TracerProvider, InMemorySpanExporter | None]:
    """Configure an OpenTelemetry TracerProvider with pluggable exporters.

    Supported exporter modes:
    - "memory": Captures spans in memory (ideal for unit tests & evaluation runs).
    - "console": Emits spans to stdout for local debugging.
    - "otlp": Exports spans to an OTLP gRPC/HTTP collector endpoint.
    - "gcp": Exports spans directly to Google Cloud Trace when installed.
    """
    global _TRACER_INITIALIZED, _IN_MEMORY_EXPORTER

    resolved_service = service_name or os.getenv(
        "OTEL_SERVICE_NAME", "voyage-concierge-agent"
    )
    resolved_mode = (
        exporter_mode or os.getenv("OTEL_EXPORTER_MODE", "memory")
    ).lower()

    resource = Resource.create(
        {
            SERVICE_NAME: resolved_service,
            "deployment.environment": os.getenv("APP_ENV", "local"),
            "agent.framework": "google-adk",
        }
    )
    provider = TracerProvider(resource=resource)
    memory_exporter: InMemorySpanExporter | None = None

    if custom_exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(custom_exporter))
    elif resolved_mode == "memory":
        memory_exporter = InMemorySpanExporter()
        _IN_MEMORY_EXPORTER = memory_exporter
        provider.add_span_processor(SimpleSpanProcessor(memory_exporter))
    elif resolved_mode == "console":
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    elif resolved_mode == "gcp":
        try:
            from opentelemetry.exporter.cloud_trace import (  # type: ignore[import-untyped]
                CloudTraceSpanExporter,
            )

            provider.add_span_processor(BatchSpanProcessor(CloudTraceSpanExporter()))
        except ImportError:
            memory_exporter = InMemorySpanExporter()
            _IN_MEMORY_EXPORTER = memory_exporter
            provider.add_span_processor(SimpleSpanProcessor(memory_exporter))
    elif resolved_mode == "otlp":
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # type: ignore[import-untyped]
                OTLPSpanExporter,
            )

            endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
            exporter = OTLPSpanExporter(endpoint=endpoint) if endpoint else OTLPSpanExporter()
            provider.add_span_processor(BatchSpanProcessor(exporter))
        except ImportError:
            memory_exporter = InMemorySpanExporter()
            _IN_MEMORY_EXPORTER = memory_exporter
            provider.add_span_processor(SimpleSpanProcessor(memory_exporter))
    else:
        memory_exporter = InMemorySpanExporter()
        _IN_MEMORY_EXPORTER = memory_exporter
        provider.add_span_processor(SimpleSpanProcessor(memory_exporter))

    trace.set_tracer_provider(provider)
    _TRACER_INITIALIZED = True
    return provider, memory_exporter


def get_tracer(name: str = "voyage_concierge") -> trace.Tracer:
    """Return an OpenTelemetry tracer for instrumenting agent components."""
    return trace.get_tracer(name)


def get_in_memory_exporter() -> InMemorySpanExporter | None:
    """Return the active in-memory span exporter if configured."""
    return _IN_MEMORY_EXPORTER


@contextmanager
def trace_span(
    span_name: str,
    *,
    attributes: dict[str, Any] | None = None,
    tracer_name: str = "voyage_concierge",
) -> Iterator[trace.Span]:
    """Context manager that opens a PII-sanitized OpenTelemetry span."""
    tracer = get_tracer(tracer_name)
    with tracer.start_as_current_span(span_name) as span:
        if attributes:
            sanitized = DEFAULT_PII_REDACTOR.redact_data(attributes)
            for key, value in sanitized.items():
                if isinstance(value, (str, bool, int, float)):
                    span.set_attribute(key, value)
                elif value is not None:
                    span.set_attribute(key, str(value))
        yield span
