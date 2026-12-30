# Voyage Concierge Agent — System Specification & Security Verification Plan

## 1. Problem Statement & Scope
Planning a multi-day trip involves fragmented research across flights, lodging,
local advisories, budget verification, personal preference recall, and high-stakes
booking confirmation. **Voyage Concierge** is a 100% synthetic, production-patterned
multi-agent travel concierge built with **Google Agent Development Kit (ADK)**.

All inventory data (airlines, hotels, advisories, traveler IDs) is strictly synthetic
and safe for public open-source distribution.

## 2. Behavioral Specification (BDD Scenarios)

### Scenario 1: Multi-Agent Research & Budget Synthesis
- **Given** a traveler asks for a 4-night Kyoto trip departing SFO on a future ISO date with a budget cap
- **When** `voyage_coordinator` delegates to `trip_planning_pipeline`
- **Then** `parallel_research_team` invokes `search_available_flights`, `search_boutique_hotels`, and `lookup_destination_travel_advisory` concurrently on `gemini-2.5-flash`
- **And** `itinerary_architect_agent` synthesizes findings on `gemini-2.5-pro` using deterministic `calculate_trip_budget_breakdown`.

### Scenario 2: Guided Tool Error Recovery
- **Given** invalid airport codes, unknown cities, or a past departure date
- **When** a research tool validates inputs against strict Pydantic v2 JSON schemas (`extra="forbid"`)
- **Then** the tool returns `ToolErrorResponse` with `status="error"`, `error_code`, `recovery_instructions`, and `valid_examples` rather than raising an unhandled exception.

### Scenario 3: Mandatory Human-in-the-Loop (HITL) Booking Gate
- **Given** a reservation totals >= $500 USD or includes non-refundable inventory
- **When** `booking_concierge_agent` calls `confirm_high_value_travel_booking`
- **Then** execution pauses via ADK `tool_context.request_confirmation(...)` and `ResumabilityConfig(is_resumable=True)`
- **And** no booking reference is issued unless `tool_confirmation.confirmed` is explicitly `True`.

### Scenario 4: Context Compaction & Non-Blocking Async Memory
- **Given** a multi-turn session exceeding the token or turn threshold
- **When** `EventsCompactionConfig`, `ContextFilterPlugin`, and `ContextCompactionPlugin` execute
- **Then** older turns are summarized into a bounded context window
- **And** `AsyncMemorySyncPlugin` schedules preference extraction and consolidation on a background `asyncio.Task` without blocking foreground latency.

## 3. Security Verification Plan

### 3.1 Input Validation & Schema Enforcement
- All tool requests validate strictly via Pydantic v2 models (`ConfigDict(extra="forbid")`), rejecting undeclared fields and raw email addresses in `traveler_id`.
- Verified by `tests/test_tools_and_schemas.py`.

### 3.2 Prompt Injection, Policy Caps & Self-Evaluation
- `VoyageSafetyAndPolicyPlugin` inspects incoming prompts (`before_model_callback`) for policy-bypass/injection patterns and supports Google Cloud Model Armor API screening (fail-closed when enabled).
- `before_tool_callback` blocks bookings above `MAX_SINGLE_BOOKING_USD`.
- `after_model_callback` executes post-generation self-evaluation to scrub accidental PII leaks or disallowed outputs.
- Verified by `tests/test_orchestration_and_guardrails.py`.

### 3.3 SQL Injection Prevention & Persistence Hygiene
- `PersistentPreferenceStore` uses 100% parameterized SQLite queries (`?` placeholders) with zero string concatenation.
- ADK `DatabaseSessionService` relies on SQLAlchemy parameterized queries.
- Verified by `tests/test_context_and_memory.py`.

### 3.4 Secret Management & PII Redaction
- Zero hardcoded API keys, passwords, or private keys exist in source code or Terraform HCL.
- `SecretManagerClient` resolves secrets via Google Cloud Secret Manager and fails closed (`SecretNotFoundError`) in `production` mode.
- `PIIRedactor` (regex + Luhn checksum + optional Google Cloud DLP) scrubs emails, credit cards, passports, phones, SSNs, and tokens prior to logging or memory persistence.
- Local development servers (`adk web`) bind strictly to `127.0.0.1` (never wildcard all-interface bindings).
- Verified by `tests/test_observability_and_pii.py`, `tests/test_infra_and_secrets.py`, and `.github/workflows/ci-eval.yml`.
