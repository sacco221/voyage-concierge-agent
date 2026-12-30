"""Strategic model routing for cost-efficient latency and high-stakes reasoning.

Routes fast lookup/extraction sub-agents to Gemini Flash and complex synthesis,
multi-day planning, and high-stakes booking agents to Gemini Pro.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class TaskComplexity(str, Enum):
    """Explicit task tiers driving strategic model selection."""

    FAST_LOOKUP = "fast_lookup"
    COORDINATOR_ROUTING = "coordinator_routing"
    STRUCTURED_PLANNING = "structured_planning"
    HIGH_STAKES_BOOKING = "high_stakes_booking"
    SELF_EVALUATION = "self_evaluation"


@dataclass(frozen=True)
class ModelRouteDecision:
    """Auditable routing result explaining why a specific Gemini model was chosen."""

    task_complexity: TaskComplexity
    selected_model: str
    rationale: str


class ModelRouter:
    """Routes each agent role or dynamic request to the most suitable Gemini model."""

    _COMPLEX_KEYWORDS = frozenset(
        {
            "itinerary",
            "multi-day",
            "optimize",
            "trade-off",
            "compare",
            "book",
            "reserve",
            "confirm",
            "refund",
            "budget breakdown",
            "visa",
            "policy",
        }
    )

    def __init__(
        self,
        *,
        fast_model: str = "gemini-2.5-flash",
        reasoning_model: str = "gemini-2.5-pro",
    ) -> None:
        self.fast_model = fast_model
        self.reasoning_model = reasoning_model

    def select_model(self, complexity: TaskComplexity) -> ModelRouteDecision:
        """Select a public Gemini model tier for a known agent task complexity."""
        if complexity in {
            TaskComplexity.FAST_LOOKUP,
            TaskComplexity.COORDINATOR_ROUTING,
            TaskComplexity.SELF_EVALUATION,
        }:
            return ModelRouteDecision(
                task_complexity=complexity,
                selected_model=self.fast_model,
                rationale=(
                    "Routed to Flash tier for low-latency tool lookup, "
                    "intent routing, or fast policy evaluation."
                ),
            )

        return ModelRouteDecision(
            task_complexity=complexity,
            selected_model=self.reasoning_model,
            rationale=(
                "Routed to Pro tier for multi-constraint itinerary synthesis "
                "or high-stakes booking verification."
            ),
        )

    def classify_and_route_prompt(self, user_prompt: str) -> ModelRouteDecision:
        """Dynamically classify an incoming user prompt into Flash vs. Pro routing."""
        normalized = user_prompt.lower()
        word_count = len(normalized.split())
        has_complex_signal = any(kw in normalized for kw in self._COMPLEX_KEYWORDS)

        if has_complex_signal or word_count >= 35:
            tier = (
                TaskComplexity.HIGH_STAKES_BOOKING
                if any(k in normalized for k in ("book", "reserve", "confirm", "pay"))
                else TaskComplexity.STRUCTURED_PLANNING
            )
            return self.select_model(tier)

        return self.select_model(TaskComplexity.FAST_LOOKUP)
