"""ADK BasePlugin capturing paired Intent-vs-Outcome JSON logs and OTel spans.

Logs every agent step and tool invocation BEFORE execution (INTENT) and AFTER
execution (OUTCOME) with correlated IDs, latency metrics, PII redaction, and
nested OpenTelemetry spans linking the entire turn from query to final answer.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any

from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from voyage_concierge.observability.logging import get_logger
from voyage_concierge.observability.pii_redactor import DEFAULT_PII_REDACTOR, PIIRedactor
from voyage_concierge.observability.tracing import get_tracer

_LOGGER = get_logger("voyage_concierge.plugins.observability")


@dataclass
class _ActiveExecutionRecord:
    """In-flight audit state pairing an INTENT log with its OUTCOME log and span."""

    correlation_id: str
    intended_action: str
    started_monotonic: float
    span: trace.Span
    span_context_token: Any


class ObservabilityAndAuditPlugin(BasePlugin):
    """Captures structured Intent vs. Outcome audit events and OpenTelemetry traces."""

    def __init__(
        self,
        *,
        name: str = "voyage_observability_audit_plugin",
        redactor: PIIRedactor | None = None,
    ) -> None:
        super().__init__(name=name)
        self._redactor = redactor or DEFAULT_PII_REDACTOR
        self._tracer = get_tracer("voyage_concierge.adk")
        self._active_runs: dict[str, _ActiveExecutionRecord] = {}
        self._active_agents: dict[str, _ActiveExecutionRecord] = {}
        self._active_tools: dict[str, _ActiveExecutionRecord] = {}

    def _start_record(
        self,
        *,
        span_name: str,
        intended_action: str,
        attributes: dict[str, Any],
    ) -> _ActiveExecutionRecord:
        correlation_id = uuid.uuid4().hex[:12]
        span = self._tracer.start_span(span_name)
        sanitized_attrs = self._redactor.redact_data(attributes)
        span.set_attribute("audit.correlation_id", correlation_id)
        span.set_attribute("audit.intended_action", intended_action)
        for key, value in sanitized_attrs.items():
            if isinstance(value, (str, bool, int, float)):
                span.set_attribute(key, value)
            elif value is not None:
                span.set_attribute(key, str(value))
        token = trace.context_api.attach(trace.set_span_in_context(span))
        return _ActiveExecutionRecord(
            correlation_id=correlation_id,
            intended_action=intended_action,
            started_monotonic=time.perf_counter(),
            span=span,
            span_context_token=token,
        )

    @staticmethod
    def _finish_record(
        record: _ActiveExecutionRecord,
        *,
        outcome_status: str,
        error: Exception | None = None,
    ) -> float:
        latency_ms = round((time.perf_counter() - record.started_monotonic) * 1000.0, 2)
        record.span.set_attribute("audit.outcome_status", outcome_status)
        record.span.set_attribute("audit.latency_ms", latency_ms)
        if error is not None:
            record.span.record_exception(error)
            record.span.set_status(Status(StatusCode.ERROR, str(error)))
        else:
            record.span.set_status(Status(StatusCode.OK))
        try:
            trace.context_api.detach(record.span_context_token)
        finally:
            record.span.end()
        return latency_ms

    async def before_run_callback(self, *, invocation_context: Any) -> Any:
        """Open root request span and emit turn-level INTENT log."""
        invocation_id = str(getattr(invocation_context, "invocation_id", uuid.uuid4().hex))
        session = getattr(invocation_context, "session", None)
        session_id = str(getattr(session, "id", "unknown"))
        user_id = str(getattr(session, "user_id", "unknown"))

        record = self._start_record(
            span_name="agent.run",
            intended_action="process_user_travel_request",
            attributes={
                "agent.invocation_id": invocation_id,
                "agent.session_id": session_id,
                "agent.user_id": user_id,
            },
        )
        self._active_runs[invocation_id] = record
        _LOGGER.info(
            "agent_audit_event",
            phase="intent",
            scope="run",
            correlation_id=record.correlation_id,
            intended_action=record.intended_action,
            invocation_id=invocation_id,
            session_id=session_id,
        )
        return None

    async def after_run_callback(self, *, invocation_context: Any) -> None:
        """Close root request span and emit turn-level OUTCOME log."""
        invocation_id = str(getattr(invocation_context, "invocation_id", ""))
        record = self._active_runs.pop(invocation_id, None)
        if record is None:
            return
        latency_ms = self._finish_record(record, outcome_status="completed")
        _LOGGER.info(
            "agent_audit_event",
            phase="outcome",
            scope="run",
            correlation_id=record.correlation_id,
            intended_action=record.intended_action,
            actual_outcome="completed",
            matched_intent=True,
            latency_ms=latency_ms,
            invocation_id=invocation_id,
        )

    async def before_agent_callback(
        self, *, agent: Any, callback_context: Any
    ) -> Any:
        """Open child agent span and log INTENT before an agent executes."""
        agent_name = str(getattr(agent, "name", "unknown_agent"))
        key = f"{getattr(callback_context, 'invocation_id', 'inv')}:{agent_name}"
        intended_action = f"execute_agent:{agent_name}"
        record = self._start_record(
            span_name=f"agent.node.{agent_name}",
            intended_action=intended_action,
            attributes={
                "agent.name": agent_name,
                "agent.model": str(getattr(agent, "model", "workflow")),
            },
        )
        self._active_agents[key] = record
        _LOGGER.info(
            "agent_audit_event",
            phase="intent",
            scope="agent",
            correlation_id=record.correlation_id,
            agent_name=agent_name,
            intended_action=intended_action,
        )
        return None

    async def after_agent_callback(
        self, *, agent: Any, callback_context: Any
    ) -> Any:
        """Close child agent span and log OUTCOME after an agent finishes."""
        agent_name = str(getattr(agent, "name", "unknown_agent"))
        key = f"{getattr(callback_context, 'invocation_id', 'inv')}:{agent_name}"
        record = self._active_agents.pop(key, None)
        if record is None:
            return None
        latency_ms = self._finish_record(record, outcome_status="completed")
        _LOGGER.info(
            "agent_audit_event",
            phase="outcome",
            scope="agent",
            correlation_id=record.correlation_id,
            agent_name=agent_name,
            intended_action=record.intended_action,
            actual_outcome="completed",
            matched_intent=True,
            latency_ms=latency_ms,
        )
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Open child tool span and explicitly record INTENT before tool execution."""
        tool_name = str(getattr(tool, "name", str(tool)))
        call_id = str(getattr(tool_context, "function_call_id", "") or uuid.uuid4().hex[:8])
        key = f"{call_id}:{tool_name}"
        sanitized_args = self._redactor.redact_data(tool_args)
        intended_action = f"invoke_tool:{tool_name}"

        record = self._start_record(
            span_name=f"agent.tool.{tool_name}",
            intended_action=intended_action,
            attributes={
                "tool.name": tool_name,
                "tool.call_id": call_id,
                "tool.arg_keys": ",".join(sorted(sanitized_args.keys())),
            },
        )
        self._active_tools[key] = record
        _LOGGER.info(
            "tool_audit_event",
            phase="intent",
            scope="tool",
            correlation_id=record.correlation_id,
            tool_name=tool_name,
            tool_call_id=call_id,
            intended_action=intended_action,
            sanitized_args=sanitized_args,
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Close child tool span and explicitly record OUTCOME after tool execution."""
        tool_name = str(getattr(tool, "name", str(tool)))
        call_id = str(getattr(tool_context, "function_call_id", "") or "")
        key = f"{call_id}:{tool_name}"
        record = self._active_tools.pop(key, None)
        if record is None:
            # Fallback lookup by tool name if runtime did not provide function_call_id.
            fallback_key = next(
                (k for k in self._active_tools if k.endswith(f":{tool_name}")), None
            )
            if fallback_key is not None:
                record = self._active_tools.pop(fallback_key)

        outcome_status = (
            str(result.get("status", "ok")) if isinstance(result, dict) else "ok"
        )
        matched_intent = outcome_status in {"ok", "confirmed", "pending_human_approval"}
        sanitized_result = self._redactor.redact_data(result)

        latency_ms = (
            self._finish_record(record, outcome_status=outcome_status)
            if record is not None
            else 0.0
        )
        _LOGGER.info(
            "tool_audit_event",
            phase="outcome",
            scope="tool",
            correlation_id=record.correlation_id if record else "uncorrelated",
            tool_name=tool_name,
            tool_call_id=call_id,
            intended_action=record.intended_action if record else f"invoke_tool:{tool_name}",
            actual_outcome=outcome_status,
            matched_intent=matched_intent,
            latency_ms=latency_ms,
            result_summary=(
                {k: sanitized_result[k] for k in list(sanitized_result.keys())[:6]}
                if isinstance(sanitized_result, dict)
                else str(sanitized_result)[:200]
            ),
        )
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        """Record an error OUTCOME paired with the tool INTENT when an exception occurs."""
        tool_name = str(getattr(tool, "name", str(tool)))
        call_id = str(getattr(tool_context, "function_call_id", "") or "")
        key = f"{call_id}:{tool_name}"
        record = self._active_tools.pop(key, None)
        latency_ms = (
            self._finish_record(record, outcome_status="exception", error=error)
            if record is not None
            else 0.0
        )
        _LOGGER.error(
            "tool_audit_event",
            phase="outcome",
            scope="tool",
            correlation_id=record.correlation_id if record else "uncorrelated",
            tool_name=tool_name,
            intended_action=record.intended_action if record else f"invoke_tool:{tool_name}",
            actual_outcome="exception",
            matched_intent=False,
            latency_ms=latency_ms,
            error_type=type(error).__name__,
            error_message=self._redactor.redact_text(str(error)),
        )
        return None
