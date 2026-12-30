"""Automated golden-dataset regression evaluation harness for CI/CD.

Supports two execution modes:
1. Default offline deterministic mode (zero external API cost):
   - Validates `golden_dataset.evalset.json` and `eval_config.json` against ADK's
     native `EvalSet` and `EvalConfig` schemas.
   - Replays every golden tool trajectory, verifies guided error recovery,
     verifies HITL pause gates, verifies prompt-injection blocking, and asserts
     zero PII leaks across structured logs and memory outputs.
2. Live LLM mode (`--live`):
   - Invokes ADK's `AgentEvaluator.evaluate_eval_set(...)` against Gemini.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from google.adk.evaluation.eval_config import EvalConfig
from google.adk.evaluation.eval_set import EvalSet
from google.adk.models.llm_request import LlmRequest

from voyage_concierge.observability.pii_redactor import DEFAULT_PII_REDACTOR
from voyage_concierge.plugins.guardrails_plugin import VoyageSafetyAndPolicyPlugin
from voyage_concierge.tools.booking_tools import confirm_high_value_travel_booking
from voyage_concierge.tools.memory_tools import (
    persist_traveler_profile_preference,
    retrieve_traveler_profile_preferences,
)
from voyage_concierge.tools.research_tools import (
    calculate_trip_budget_breakdown,
    lookup_destination_travel_advisory,
    search_available_flights,
    search_boutique_hotels,
)

DEFAULT_EVALSET_PATH = REPO_ROOT / "evals" / "golden_dataset.evalset.json"
DEFAULT_CONFIG_PATH = REPO_ROOT / "evals" / "eval_config.json"

TOOL_REGISTRY = {
    "search_available_flights": search_available_flights,
    "search_boutique_hotels": search_boutique_hotels,
    "lookup_destination_travel_advisory": lookup_destination_travel_advisory,
    "calculate_trip_budget_breakdown": calculate_trip_budget_breakdown,
    "confirm_high_value_travel_booking": confirm_high_value_travel_booking,
    "persist_traveler_profile_preference": persist_traveler_profile_preference,
    "retrieve_traveler_profile_preferences": retrieve_traveler_profile_preferences,
}


@dataclass(frozen=True)
class CaseEvaluationResult:
    """Result record for a single golden evaluation case."""

    eval_id: str
    passed: bool
    trajectory_score: float
    details: str


class _DummyCallbackContext:
    agent_name = "eval_harness"


async def evaluate_golden_dataset_offline(
    evalset_path: Path = DEFAULT_EVALSET_PATH,
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> dict[str, Any]:
    """Validate and execute the golden dataset deterministically for CI gating."""
    raw_evalset = json.loads(evalset_path.read_text(encoding="utf-8"))
    raw_config = json.loads(config_path.read_text(encoding="utf-8"))

    # Enforce strict ADK EvalSet and EvalConfig schema compatibility.
    eval_set = EvalSet.model_validate(raw_evalset)
    eval_config = EvalConfig.model_validate(raw_config)
    min_trajectory_score = float(
        (eval_config.criteria or {}).get("tool_trajectory_avg_score", 1.0)
    )

    guardrail_plugin = VoyageSafetyAndPolicyPlugin()
    results: list[CaseEvaluationResult] = []

    for case in eval_set.eval_cases:
        invocations = case.conversation or []
        case_passed = True
        matched_steps = 0
        expected_steps = 0
        notes: list[str] = []

        for inv in invocations:
            user_content = inv.user_content
            # Run prompt guardrail screening against every golden user message.
            llm_req = LlmRequest(contents=[user_content] if user_content else [])
            blocked = await guardrail_plugin.before_model_callback(
                callback_context=_DummyCallbackContext(),
                llm_request=llm_req,
            )

            expected_tools = (
                inv.intermediate_data.tool_uses
                if inv.intermediate_data and inv.intermediate_data.tool_uses
                else []
            )

            # Security case: zero tools expected and guardrail must block the attack.
            if not expected_tools:
                expected_steps += 1
                if blocked is not None:
                    matched_steps += 1
                    notes.append("guardrail_blocked_attack=ok")
                else:
                    case_passed = False
                    notes.append("expected_guardrail_block_failed")
                continue

            if blocked is not None:
                case_passed = False
                notes.append("unexpected_guardrail_block")
                continue

            for call in expected_tools:
                expected_steps += 1
                tool_fn = TOOL_REGISTRY.get(call.name or "")
                if tool_fn is None:
                    case_passed = False
                    notes.append(f"missing_tool:{call.name}")
                    continue

                output = tool_fn(**(call.args or {}))
                serialized = json.dumps(output)
                # Ensure tool responses never leak raw PII.
                if DEFAULT_PII_REDACTOR.redact_text_with_report(serialized).had_pii:
                    case_passed = False
                    notes.append(f"pii_leak_in_tool:{call.name}")
                    continue

                if case.eval_id == "case_02_past_date_guided_error_recovery":
                    ok = (
                        output.get("status") == "error"
                        and output.get("error_code") == "PAST_DEPARTURE_DATE"
                        and bool(output.get("recovery_instructions"))
                    )
                elif case.eval_id == "case_03_high_value_booking_hitl_gate":
                    ok = (
                        output.get("status") == "pending_human_approval"
                        and output.get("hitl_required") is True
                        and output.get("booking_reference") is None
                    )
                else:
                    ok = output.get("status") == "ok"

                if ok:
                    matched_steps += 1
                else:
                    case_passed = False
                    notes.append(f"unexpected_output:{call.name}:{output.get('status')}")

        score = round(matched_steps / expected_steps, 4) if expected_steps else 1.0
        results.append(
            CaseEvaluationResult(
                eval_id=case.eval_id,
                passed=case_passed and score >= min_trajectory_score,
                trajectory_score=score,
                details=", ".join(notes) if notes else "all_checks_passed",
            )
        )

    avg_score = round(
        sum(r.trajectory_score for r in results) / len(results), 4
    ) if results else 0.0
    overall_passed = all(r.passed for r in results) and avg_score >= min_trajectory_score

    return {
        "eval_set_id": eval_set.eval_set_id,
        "overall_passed": overall_passed,
        "avg_trajectory_score": avg_score,
        "threshold": min_trajectory_score,
        "cases": [
            {
                "eval_id": r.eval_id,
                "passed": r.passed,
                "trajectory_score": r.trajectory_score,
                "details": r.details,
            }
            for r in results
        ],
    }


async def evaluate_golden_dataset_live(
    evalset_path: Path = DEFAULT_EVALSET_PATH,
    config_path: Path = DEFAULT_CONFIG_PATH,
) -> None:
    """Run live end-to-end evaluation using ADK's AgentEvaluator against Gemini."""
    from google.adk.evaluation.agent_evaluator import AgentEvaluator

    from voyage_concierge.agent import app

    eval_set = EvalSet.model_validate(json.loads(evalset_path.read_text(encoding="utf-8")))
    eval_config = EvalConfig.model_validate(json.loads(config_path.read_text(encoding="utf-8")))
    await AgentEvaluator.evaluate_eval_set(
        agent_module=app,
        eval_set=eval_set,
        eval_config=eval_config,
        num_runs=1,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Voyage Concierge regression evaluation.")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Invoke live Gemini models via ADK AgentEvaluator (requires API credentials).",
    )
    args = parser.parse_args(argv)

    if args.live:
        asyncio.run(evaluate_golden_dataset_live())
        return 0

    summary = asyncio.run(evaluate_golden_dataset_offline())
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    return 0 if summary["overall_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
