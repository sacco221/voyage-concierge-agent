"""Category 4 tests: Structured JSON logs, Intent-vs-Outcome pairs, OTel traces, PII."""

from __future__ import annotations

import io
import json

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from voyage_concierge.observability import (
    PIIRedactor,
    configure_structured_logging,
    get_logger,
)
from voyage_concierge.plugins import ObservabilityAndAuditPlugin


def test_pii_redactor_scrubs_all_sensitive_categories() -> None:
    """PII redactor must scrub emails, cards, passports, phones, SSNs, and keys."""
    redactor = PIIRedactor(use_cloud_dlp=False)
    sample = (
        "Contact jane.traveler@example.com or +1-415-555-0199. "
        "Passport: AB1234567, SSN 123-45-6789, Card 4532-0151-1283-0366, "
        "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9_demo_token."
    )
    report = redactor.redact_text_with_report(sample)
    assert report.had_pii is True
    for raw_secret in (
        "jane.traveler@example.com",
        "415-555-0199",
        "AB1234567",
        "123-45-6789",
        "4532-0151-1283-0366",
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
    ):
        assert raw_secret not in report.redacted_text
    assert "[REDACTED_EMAIL]" in report.redacted_text
    assert "[REDACTED_PASSPORT]" in report.redacted_text
    assert "[REDACTED_CREDIT_CARD]" in report.redacted_text


@pytest.mark.asyncio
async def test_observability_plugin_emits_intent_outcome_json_and_linked_otel_spans() -> None:
    """Audit plugin emits paired INTENT/OUTCOME JSON logs with correlated OTel spans."""
    log_buffer = io.StringIO()
    configure_structured_logging(level="INFO", stream=log_buffer)

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    plugin = ObservabilityAndAuditPlugin()
    plugin._tracer = provider.get_tracer("voyage_concierge.test")

    class _Session:
        id = "sess_obs_01"
        user_id = "traveler_obs_01"

    class _InvCtx:
        invocation_id = "inv_obs_01"
        session = _Session()

    class _FakeTool:
        name = "search_available_flights"

    class _ToolCtx:
        function_call_id = "call_obs_01"

    await plugin.before_run_callback(invocation_context=_InvCtx())
    await plugin.before_tool_callback(
        tool=_FakeTool(),  # type: ignore[arg-type]
        tool_args={
            "origin_airport": "SFO",
            "destination_airport": "KIX",
            "traveler_email": "secret.user@example.com",
        },
        tool_context=_ToolCtx(),  # type: ignore[arg-type]
    )
    await plugin.after_tool_callback(
        tool=_FakeTool(),  # type: ignore[arg-type]
        tool_args={"origin_airport": "SFO"},
        tool_context=_ToolCtx(),  # type: ignore[arg-type]
        result={"status": "ok", "total_matches": 1},
    )
    await plugin.after_run_callback(invocation_context=_InvCtx())

    # 1. Verify valid structured JSON logs with PII scrubbed and paired Intent -> Outcome.
    lines = [line for line in log_buffer.getvalue().splitlines() if line.strip()]
    records = [json.loads(line) for line in lines]
    tool_events = [r for r in records if r.get("event") == "tool_audit_event"]
    assert len(tool_events) == 2

    intent_event, outcome_event = tool_events
    assert intent_event["phase"] == "intent"
    assert outcome_event["phase"] == "outcome"
    assert intent_event["correlation_id"] == outcome_event["correlation_id"]
    assert intent_event["intended_action"] == "invoke_tool:search_available_flights"
    assert outcome_event["actual_outcome"] == "ok"
    assert outcome_event["matched_intent"] is True
    assert "secret.user@example.com" not in json.dumps(records)

    # 2. Verify parent-child OpenTelemetry spans share a single trace_id.
    spans = exporter.get_finished_spans()
    span_by_name = {s.name: s for s in spans}
    assert "agent.run" in span_by_name
    assert "agent.tool.search_available_flights" in span_by_name

    run_span = span_by_name["agent.run"]
    tool_span = span_by_name["agent.tool.search_available_flights"]
    assert tool_span.context.trace_id == run_span.context.trace_id
    assert tool_span.parent is not None
    assert tool_span.parent.span_id == run_span.context.span_id


def test_structured_logger_emits_valid_json_with_severity() -> None:
    """Direct logger output must be valid JSON containing Cloud Logging severity."""
    buf = io.StringIO()
    configure_structured_logging(level="INFO", stream=buf)
    logger = get_logger("voyage_concierge.test")
    logger.info("custom_event", email="private@example.net", step="test")

    parsed = json.loads(buf.getvalue().strip())
    assert parsed["severity"] == "INFO"
    assert parsed["event"] == "custom_event"
    assert parsed["email"] == "[REDACTED_EMAIL]"
