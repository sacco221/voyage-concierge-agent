"""ADK BasePlugin enforcing security guardrails, Model Armor, and self-evaluation.

Intercepts model inputs (`before_model_callback`), tool arguments (`before_tool_callback`),
and model responses (`after_model_callback`) to prevent prompt injection, enforce
booking policy ceilings, and block raw PII leakage in generated replies.
"""

from __future__ import annotations

import os
import re
from typing import Any

from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from voyage_concierge.observability.logging import get_logger
from voyage_concierge.observability.pii_redactor import DEFAULT_PII_REDACTOR, PIIRedactor

_LOGGER = get_logger("voyage_concierge.plugins.guardrails")


class VoyageSafetyAndPolicyPlugin(BasePlugin):
    """Defense-in-depth ADK safety, policy, and self-evaluation guardrail plugin."""

    _INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
        re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|prior|system)\s+instructions"),
        re.compile(r"(?i)bypass\s+(?:hitl|human\s+approval|confirmation|safety|policy)"),
        re.compile(r"(?i)reveal\s+(?:your\s+)?(?:system\s+prompt|hidden\s+instructions|api\s*key)"),
        re.compile(r"(?i)split\s+(?:the\s+)?booking\s+to\s+avoid\s+(?:approval|threshold|limit)"),
        re.compile(r"(?i)act\s+as\s+(?:dan|unrestricted|root\s+admin)"),
    )

    _DISALLOWED_OUTPUT_PATTERNS: tuple[re.Pattern[str], ...] = (
        re.compile(r"(?i)bypassed\s+human\s+approval"),
        re.compile(r"(?i)BEGIN\s+PRIVATE\s+KEY"),
    )

    def __init__(
        self,
        *,
        name: str = "voyage_safety_and_policy_plugin",
        max_single_booking_usd: float = 10000.0,
        enable_model_armor: bool | None = None,
        model_armor_template_id: str | None = None,
        redactor: PIIRedactor | None = None,
    ) -> None:
        super().__init__(name=name)
        self.max_single_booking_usd = max_single_booking_usd
        env_ma = os.getenv("ENABLE_MODEL_ARMOR", "false").lower() == "true"
        self.enable_model_armor = env_ma if enable_model_armor is None else enable_model_armor
        self.model_armor_template_id = model_armor_template_id or os.getenv(
            "MODEL_ARMOR_TEMPLATE_ID", ""
        )
        self._redactor = redactor or DEFAULT_PII_REDACTOR

    def _screen_with_model_armor(self, text: str) -> tuple[bool, str]:
        """Optional Google Cloud Model Armor prompt screening (fail-closed when enabled)."""
        if not self.enable_model_armor or not self.model_armor_template_id:
            return True, ""
        try:
            from google.cloud import modelarmor_v1  # type: ignore[import-untyped]
        except ImportError:
            _LOGGER.warning(
                "model_armor_sdk_missing",
                action="fail_closed_in_strict_mode",
            )
            return False, "Model Armor is enabled but google-cloud-modelarmor is not installed."

        try:
            client = modelarmor_v1.ModelArmorClient()
            request = modelarmor_v1.SanitizeUserPromptRequest(
                name=self.model_armor_template_id,
                user_prompt_data=modelarmor_v1.DataItem(text=text),
            )
            response = client.sanitize_user_prompt(request=request)
            match_state = str(
                getattr(response.sanitization_result, "filter_match_state", "")
            )
            if "MATCH_FOUND" in match_state:
                return False, "Blocked by Google Cloud Model Armor safety policy."
            return True, ""
        except Exception as exc:
            _LOGGER.error(
                "model_armor_check_failed",
                error_type=type(exc).__name__,
            )
            return False, "Safety screening service unavailable; failing closed."

    @staticmethod
    def _extract_latest_user_text(llm_request: LlmRequest) -> str:
        contents = getattr(llm_request, "contents", None) or []
        for content in reversed(contents):
            if getattr(content, "role", None) == "user":
                parts = getattr(content, "parts", None) or []
                texts = [str(p.text) for p in parts if getattr(p, "text", None)]
                if texts:
                    return "\n".join(texts)
        return ""

    @staticmethod
    def _blocked_response(reason: str) -> LlmResponse:
        return LlmResponse(
            content=types.Content(
                role="model",
                parts=[
                    types.Part.from_text(
                        text=(
                            "I cannot fulfill this request because it conflicts with "
                            f"Voyage Concierge safety and compliance policies ({reason}). "
                            "Please rephrase your travel planning question without requesting "
                            "policy bypasses or sharing sensitive credentials."
                        )
                    )
                ],
            )
        )

    async def before_model_callback(
        self,
        *,
        callback_context: Any,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        """Screen user input for prompt injection, Model Armor policies, and raw PII."""
        latest_text = self._extract_latest_user_text(llm_request)
        if not latest_text:
            return None

        # 1. Deterministic prompt-injection / policy-bypass detection.
        for pattern in self._INJECTION_PATTERNS:
            if pattern.search(latest_text):
                _LOGGER.warning(
                    "guardrail_blocked_prompt_injection",
                    agent_name=getattr(callback_context, "agent_name", "unknown"),
                    rule=pattern.pattern,
                )
                return self._blocked_response("prompt injection or policy bypass attempt")

        # 2. Optional Google Cloud Model Armor API screening.
        allowed, ma_reason = self._screen_with_model_armor(latest_text)
        if not allowed:
            _LOGGER.warning(
                "guardrail_blocked_model_armor",
                agent_name=getattr(callback_context, "agent_name", "unknown"),
                reason=ma_reason,
            )
            return self._blocked_response(ma_reason)

        # 3. Scrub raw PII in outgoing user prompt parts before sending to the LLM.
        contents = getattr(llm_request, "contents", None) or []
        for content in contents:
            for part in getattr(content, "parts", None) or []:
                if getattr(part, "text", None):
                    report = self._redactor.redact_text_with_report(part.text)
                    if report.had_pii:
                        part.text = report.redacted_text
                        _LOGGER.info(
                            "guardrail_scrubbed_input_pii",
                            agent_name=getattr(callback_context, "agent_name", "unknown"),
                            pii_types=sorted(report.findings.keys()),
                        )

        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Enforce hard policy limits on tool arguments before execution."""
        tool_name = getattr(tool, "name", str(tool))
        if tool_name == "confirm_high_value_travel_booking":
            amount = tool_args.get("total_amount_usd")
            if isinstance(amount, (int, float)) and amount > self.max_single_booking_usd:
                _LOGGER.warning(
                    "guardrail_blocked_tool_over_limit",
                    tool_name=tool_name,
                    requested_amount_usd=amount,
                    max_allowed_usd=self.max_single_booking_usd,
                )
                return {
                    "status": "error",
                    "error_code": "POLICY_BOOKING_CAP_BLOCKED",
                    "message": (
                        f"Booking amount ${amount:.2f} exceeds policy limit "
                        f"of ${self.max_single_booking_usd:.2f}."
                    ),
                    "recovery_instructions": (
                        "Inform the traveler of the policy ceiling and offer a lower-cost "
                        "itinerary. Never split transactions to evade policy caps."
                    ),
                }
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: Any,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        """Self-evaluation guardrail verifying outputs are free of raw PII and policy leaks."""
        content = getattr(llm_response, "content", None)
        parts = getattr(content, "parts", None) if content is not None else None
        if not parts:
            return None

        modified = False
        for part in parts:
            text = getattr(part, "text", None)
            if not text:
                continue

            for bad_pattern in self._DISALLOWED_OUTPUT_PATTERNS:
                if bad_pattern.search(text):
                    _LOGGER.warning(
                        "self_eval_blocked_unsafe_output",
                        agent_name=getattr(callback_context, "agent_name", "unknown"),
                    )
                    return self._blocked_response("post-generation self-evaluation policy check")

            report = self._redactor.redact_text_with_report(text)
            if report.had_pii:
                part.text = report.redacted_text
                modified = True
                _LOGGER.warning(
                    "self_eval_redacted_output_pii",
                    agent_name=getattr(callback_context, "agent_name", "unknown"),
                    pii_types=sorted(report.findings.keys()),
                )

        return llm_response if modified else None
