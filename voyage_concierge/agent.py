"""Multi-agent ADK orchestration and production App assembly for Voyage Concierge.

Architecture:
    voyage_coordinator (LlmAgent, Flash)
      ├── trip_planning_pipeline (SequentialAgent)
      │     ├── parallel_research_team (ParallelAgent)
      │     │     ├── flight_research_agent (LlmAgent, Flash)
      │     │     └── hotel_and_advisory_agent (LlmAgent, Flash)
      │     └── itinerary_architect_agent (LlmAgent, Pro)
      └── booking_concierge_agent (LlmAgent, Pro + HITL confirmation)

Wrapped in an ADK `App` configured with:
- `EventsCompactionConfig` + `ContextFilterPlugin` + `ContextCompactionPlugin`
- `ContextCacheConfig` for system prompt / catalog caching
- `ResumabilityConfig(is_resumable=True)` for Human-in-the-Loop pause/resume
- `VoyageSafetyAndPolicyPlugin`, `ObservabilityAndAuditPlugin`, and `AsyncMemorySyncPlugin`
"""

from __future__ import annotations

from google.adk.agents import LlmAgent, ParallelAgent, SequentialAgent
from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.apps import App, ResumabilityConfig
from google.adk.apps.app import EventsCompactionConfig
from google.adk.plugins.context_filter_plugin import ContextFilterPlugin
from google.adk.runners import Runner
from google.adk.tools.preload_memory_tool import PreloadMemoryTool

from voyage_concierge.config import AppSettings
from voyage_concierge.memory.async_memory_manager import (
    AsyncMemoryConsolidationManager,
    build_memory_service,
)
from voyage_concierge.memory.persistent_store import (
    PersistentPreferenceStore,
    build_session_service,
    get_default_preference_store,
)
from voyage_concierge.model_routing import ModelRouter, TaskComplexity
from voyage_concierge.observability.logging import configure_structured_logging
from voyage_concierge.observability.tracing import configure_tracing
from voyage_concierge.plugins.context_compaction_plugin import (
    AsyncMemorySyncPlugin,
    ContextCompactionPlugin,
)
from voyage_concierge.plugins.guardrails_plugin import VoyageSafetyAndPolicyPlugin
from voyage_concierge.plugins.observability_plugin import ObservabilityAndAuditPlugin
from voyage_concierge.prompts import (
    BOOKING_CONCIERGE_CONSTITUTION,
    COORDINATOR_CONSTITUTION,
    FLIGHT_RESEARCHER_CONSTITUTION,
    GLOBAL_AGENT_CONSTITUTION,
    HOTEL_ADVISORY_RESEARCHER_CONSTITUTION,
    ITINERARY_ARCHITECT_CONSTITUTION,
)
from voyage_concierge.tools.booking_tools import build_hitl_booking_tool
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


def build_agent_hierarchy(
    settings: AppSettings | None = None,
) -> LlmAgent:
    """Assemble the multi-agent Coordinator -> Sequential(Parallel, Architect) + Booking graph."""
    cfg = settings or AppSettings()
    router = ModelRouter(
        fast_model=cfg.fast_model_name,
        reasoning_model=cfg.reasoning_model_name,
    )

    fast_model = router.select_model(TaskComplexity.FAST_LOOKUP).selected_model
    coordinator_model = router.select_model(
        TaskComplexity.COORDINATOR_ROUTING
    ).selected_model
    planning_model = router.select_model(
        TaskComplexity.STRUCTURED_PLANNING
    ).selected_model
    booking_model = router.select_model(
        TaskComplexity.HIGH_STAKES_BOOKING
    ).selected_model

    # Fast parallel specialists (Flash tier)
    flight_research_agent = LlmAgent(
        name="flight_research_agent",
        model=fast_model,
        description="Searches verified synthetic flights by IATA route, ISO date, and cabin class.",
        instruction=FLIGHT_RESEARCHER_CONSTITUTION,
        tools=[search_available_flights],
        output_key="flight_research_notes",
    )

    hotel_and_advisory_agent = LlmAgent(
        name="hotel_and_advisory_agent",
        model=fast_model,
        description="Searches boutique hotels and looks up destination visa/transit advisories.",
        instruction=HOTEL_ADVISORY_RESEARCHER_CONSTITUTION,
        tools=[search_boutique_hotels, lookup_destination_travel_advisory],
        output_key="hotel_advisory_notes",
    )

    parallel_research_team = ParallelAgent(
        name="parallel_research_team",
        description="Runs flight, hotel, and travel advisory searches concurrently for low latency.",
        sub_agents=[flight_research_agent, hotel_and_advisory_agent],
    )

    # Complex itinerary synthesis specialist (Pro tier)
    itinerary_architect_agent = LlmAgent(
        name="itinerary_architect_agent",
        model=planning_model,
        description=(
            "Synthesizes flight research, hotel options, advisories, and deterministic budget "
            "calculations into a tailored multi-day itinerary."
        ),
        instruction=ITINERARY_ARCHITECT_CONSTITUTION,
        tools=[calculate_trip_budget_breakdown],
        output_key="final_itinerary_plan",
    )

    trip_planning_pipeline = SequentialAgent(
        name="trip_planning_pipeline",
        description=(
            "Sequential workflow that executes parallel destination research first, "
            "then hands verified findings to the Itinerary Architect."
        ),
        sub_agents=[parallel_research_team, itinerary_architect_agent],
    )

    # High-stakes reservation specialist (Pro tier + Human-in-the-Loop confirmation)
    booking_concierge_agent = LlmAgent(
        name="booking_concierge_agent",
        model=booking_model,
        description=(
            "Executes verified travel bookings with mandatory Human-in-the-Loop approval "
            "for high-value or non-refundable reservations."
        ),
        instruction=BOOKING_CONCIERGE_CONSTITUTION,
        tools=[build_hitl_booking_tool(), calculate_trip_budget_breakdown],
        output_key="booking_result",
    )

    # Root Coordinator orchestrating delegation and long-term preference memory
    coordinator = LlmAgent(
        name="voyage_coordinator",
        model=coordinator_model,
        description="Root Voyage Concierge coordinator managing travel planning and bookings.",
        global_instruction=GLOBAL_AGENT_CONSTITUTION,
        instruction=COORDINATOR_CONSTITUTION,
        tools=[
            PreloadMemoryTool(),
            persist_traveler_profile_preference,
            retrieve_traveler_profile_preferences,
        ],
        sub_agents=[trip_planning_pipeline, booking_concierge_agent],
    )
    return coordinator


def build_app(
    *,
    settings: AppSettings | None = None,
    memory_manager: AsyncMemoryConsolidationManager | None = None,
    preference_store: PersistentPreferenceStore | None = None,
) -> App:
    """Create the production ADK App with compaction, caching, resumability, and plugins."""
    cfg = settings or AppSettings()
    active_store = preference_store or get_default_preference_store(cfg.memory_db_path)
    active_memory_manager = memory_manager or AsyncMemoryConsolidationManager(
        store=active_store,
        memory_service=build_memory_service(cfg),
    )

    root = build_agent_hierarchy(cfg)

    return App(
        name=cfg.app_name,
        root_agent=root,
        resumability_config=ResumabilityConfig(is_resumable=True),
        events_compaction_config=EventsCompactionConfig(
            compaction_interval=cfg.compaction_interval,
            overlap_size=cfg.compaction_overlap_size,
            token_threshold=cfg.compaction_token_threshold,
            event_retention_size=cfg.max_history_invocations,
        ),
        context_cache_config=ContextCacheConfig(
            cache_intervals=10,
            ttl_seconds=cfg.context_cache_ttl_seconds,
            min_tokens=1024,
        ),
        plugins=[
            ObservabilityAndAuditPlugin(),
            VoyageSafetyAndPolicyPlugin(
                max_single_booking_usd=cfg.max_single_booking_usd,
                enable_model_armor=cfg.enable_model_armor,
                model_armor_template_id=cfg.model_armor_template_id,
            ),
            ContextFilterPlugin(
                num_invocations_to_keep=cfg.max_history_invocations,
            ),
            ContextCompactionPlugin(
                max_context_tokens=cfg.compaction_token_threshold,
                recent_turns_to_keep=4,
            ),
            AsyncMemorySyncPlugin(manager=active_memory_manager),
        ],
    )


def build_runner(
    *,
    settings: AppSettings | None = None,
    configure_observability: bool = True,
) -> tuple[Runner, AsyncMemoryConsolidationManager]:
    """Assemble a complete ADK Runner with persistent sessions, memory, and observability."""
    cfg = settings or AppSettings.load()
    if configure_observability:
        configure_tracing(
            service_name=cfg.otel_service_name,
            exporter_mode=cfg.otel_exporter_mode,
        )
        configure_structured_logging(level=cfg.log_level)

    session_service = build_session_service(cfg)
    memory_service = build_memory_service(cfg)
    store = get_default_preference_store(cfg.memory_db_path)
    memory_manager = AsyncMemoryConsolidationManager(
        store=store,
        memory_service=memory_service,
    )
    adk_app = build_app(
        settings=cfg,
        memory_manager=memory_manager,
        preference_store=store,
    )
    runner = Runner(
        app=adk_app,
        session_service=session_service,
        memory_service=memory_service,
        auto_create_session=True,
    )
    return runner, memory_manager


# Standard ADK CLI (`adk web`, `adk run`, `agents-cli`) module-level exports.
app = build_app()
root_agent = app.root_agent
