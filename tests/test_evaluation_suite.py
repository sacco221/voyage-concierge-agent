"""Automated golden-dataset regression evaluation tests executed in CI."""

from __future__ import annotations

import pytest

from evals.run_eval_suite import evaluate_golden_dataset_offline


@pytest.mark.asyncio
async def test_golden_evaluation_suite_meets_regression_thresholds() -> None:
    """All golden evaluation cases must pass trajectory, HITL, error, and safety checks."""
    summary = await evaluate_golden_dataset_offline()
    assert summary["overall_passed"] is True, f"Eval regressions detected: {summary}"
    assert summary["avg_trajectory_score"] == 1.0
    assert len(summary["cases"]) == 4
