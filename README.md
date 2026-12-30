# Voyage Concierge Agent

A synthetic, production-patterned **Multi-Agent Travel Planner & Booking Concierge** built with **Google Agent Development Kit (ADK)**, demonstrating end-to-end **AgentOps** engineering across tool design, context & memory engineering, multi-agent orchestration, observability & PII redaction, automated evaluation, and Terraform Infrastructure as Code.

> **Synthetic Demo Notice:** All flight routes, boutique hotels, travel advisories, and traveler IDs in this repository are 100% synthetic sample data designed for safe public demonstration.

---

## Architecture

```mermaid
flowchart TD
    User["Traveler Request"] --> Plugins["ADK App Plugins
Observability & Audit (Intent/Outcome + OTel)
Safety & Policy Guardrails (Model Armor + Self-Eval)
Context Compaction & Filter + Async Memory Sync"]
    Plugins --> Coord["voyage_coordinator
(LlmAgent · gemini-2.5-flash)
PreloadMemoryTool + Preference Tools"]

    Coord --> Pipeline["trip_planning_pipeline
(SequentialAgent)"]
    Coord --> Booking["booking_concierge_agent
(LlmAgent · gemini-2.5-pro)"]

    Pipeline --> Parallel["parallel_research_team
(ParallelAgent)"]
    Parallel --> Flight["flight_research_agent
(gemini-2.5-flash)"]
    Parallel --> Hotel["hotel_and_advisory_agent
(gemini-2.5-flash)"]

    Parallel --> Architect["itinerary_architect_agent
(gemini-2.5-pro)
Deterministic Budget Breakdown"]

    Booking --> HITL{"Booking >= $500 USD
or Non-Refundable?"}
    HITL -- Yes --> Pause["ADK request_confirmation()
ResumabilityConfig Pause/Resume"]
    HITL -- No --> Confirm["Issue Synthetic Booking Ref"]
    Pause -- Approved --> Confirm
    Pause -- Declined --> Cancel["Safe Cancellation (No Charge)"]

    Plugins -. Async Non-Blocking .-> AsyncMem["AsyncMemoryConsolidationManager
PII Redactor -> SQLite / Memory Bank"]
    Plugins --> SessionDB["ADK DatabaseSessionService
(SQLite / Cloud SQL PostgreSQL)"]
```

---

## AgentOps Code Review Matrix (19 / 19 Coverage)

| Category | Criterion | Implementation Evidence | Verification |
| :--- | :--- | :--- | :--- |
| **1. Tool & Interface Design** | Comprehensive Tool Docstrings | Google-style docstrings with purpose, constraints, all parameter specs, and return schemas across `voyage_concierge/tools/research_tools.py`, `booking_tools.py`, `memory_tools.py` | `tests/test_tools_and_schemas.py` |
| | Descriptive Naming | Specific verb-noun domain tools (`search_available_flights`, `search_boutique_hotels`, `lookup_destination_travel_advisory`, `calculate_trip_budget_breakdown`, `confirm_high_value_travel_booking`, `persist_traveler_profile_preference`, `retrieve_traveler_profile_preferences`) | `tests/test_tools_and_schemas.py` |
| | Explicit JSON Schemas | Strict Pydantic v2 input/output models (`ConfigDict(extra="forbid")`) + JSON schema export in `voyage_concierge/schemas.py` | `tests/test_tools_and_schemas.py` |
| | Guided Error Handling | Structured `ToolErrorResponse` with `error_code`, `recovery_instructions`, `suggested_next_tool`, and `valid_examples` — zero raw crashes | `tests/test_tools_and_schemas.py` |
| **2. Context & Memory** | Robust System Instructions | Explicit XML-structured Agent Constitutions (persona, domain rules, safety/PII/HITL laws, refusal boundaries) in `voyage_concierge/prompts.py` | `tests/test_context_and_memory.py` |
| | History Compaction | ADK `EventsCompactionConfig` + `ContextCacheConfig` + `ContextFilterPlugin` in `voyage_concierge/agent.py` + token-budget sliding-window summarizer in `voyage_concierge/plugins/context_compaction_plugin.py` | `tests/test_context_and_memory.py` |
| | Persistent Session State | ADK `DatabaseSessionService` (SQLite/PostgreSQL) & `VertexAiSessionService` factory + parameterized SQLite `PersistentPreferenceStore` + `VertexAISearchKnowledgeStore` in `voyage_concierge/memory/persistent_store.py` | `tests/test_context_and_memory.py` |
| | Async Memory Operations | Non-blocking `asyncio.create_task` background extraction & consolidation worker (`AsyncMemoryConsolidationManager`) + `AsyncMemorySyncPlugin` + `PreloadMemoryTool` in `voyage_concierge/memory/async_memory_manager.py` | `tests/test_context_and_memory.py` |
| **3. Orchestration & Logic** | Multi-Agent Patterns | ADK `LlmAgent` Coordinator delegating to `SequentialAgent` (`ParallelAgent` research team → Architect) and Booking Specialist in `voyage_concierge/agent.py` | `tests/test_orchestration_and_guardrails.py` |
| | Strategic Model Routing | `ModelRouter` (`voyage_concierge/model_routing.py`) routes fast lookup/coordinator tasks to `gemini-2.5-flash` and itinerary synthesis / high-stakes booking to `gemini-2.5-pro` | `tests/test_orchestration_and_guardrails.py` |
| | Guardrails & Policy Plugins | `VoyageSafetyAndPolicyPlugin(BasePlugin)` (`voyage_concierge/plugins/guardrails_plugin.py`) with prompt-injection screening, Google Cloud Model Armor adapter, tool cap enforcement, and post-model self-evaluation PII filter | `tests/test_orchestration_and_guardrails.py` |
| | Human-in-the-Loop Hooks | `ResumabilityConfig(is_resumable=True)` + `FunctionTool(..., require_confirmation=...)` + explicit `tool_context.request_confirmation(...)` pause/approve/reject gate in `voyage_concierge/tools/booking_tools.py` | `tests/test_orchestration_and_guardrails.py` |
| **4. Observability & Tracing** | Structured JSON Logging | `structlog` JSON logger with Cloud Logging `severity`, UTC timestamps, and trace correlation in `voyage_concierge/observability/logging.py` (zero `print()` calls in app code) | `tests/test_observability_and_pii.py` |
| | Intent vs. Outcome Capture | `ObservabilityAndAuditPlugin(BasePlugin)` (`voyage_concierge/plugins/observability_plugin.py`) emits paired `phase="intent"` (before execution) and `phase="outcome"` (after execution) events linked by `correlation_id` | `tests/test_observability_and_pii.py` |
| | Distributed Tracing | OpenTelemetry `TracerProvider` (`voyage_concierge/observability/tracing.py`) linking parent-child spans (`agent.run` → `agent.node.*` → `agent.tool.*` → `memory.async_consolidate`) with Cloud Trace / OTLP / Memory exporters | `tests/test_observability_and_pii.py` |
| | PII Redaction | Active `PIIRedactor` (`voyage_concierge/observability/pii_redactor.py`) with Luhn card validation, passport/email/phone/SSN/token scrubbing, and optional Google Cloud DLP API wired into logs, memory, and model callbacks | `tests/test_observability_and_pii.py` |
| **5. Infrastructure & CI/CD** | Automated Evaluation Suites | ADK-schema-validated `evals/golden_dataset.evalset.json` + `evals/eval_config.json` + offline/live regression harness `evals/run_eval_suite.py` + GitHub Actions workflow `.github/workflows/ci-eval.yml` | `tests/test_evaluation_suite.py` |
| | Infrastructure as Code | Complete Terraform stack in `infra/terraform/` (GCP APIs, least-privilege Service Account, Secret Manager, Cloud SQL PostgreSQL, Artifact Registry, Cloud Run v2) + `Dockerfile` + `Makefile` + ADK CLI / Agent Starter Pack commands | `tests/test_infra_and_secrets.py` |
| | Secure Secret Management | `SecretManagerClient` (`voyage_concierge/secrets.py`) fetching secrets from Google Cloud Secret Manager with fail-closed production enforcement and zero hardcoded keys | `tests/test_infra_and_secrets.py` |

---

## Quick Start (Local Development)

### 1. Install Dependencies
```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```
*(Or with standard `pip`: `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`)*

### 2. Run Unit Tests, Golden Evaluation Suite, and Offline Readiness Check
No live API keys are required to verify the complete test suite and golden regression harness:
```bash
.venv/bin/pytest tests/
.venv/bin/python evals/run_eval_suite.py
.venv/bin/python main.py --check-readiness
```

### 3. Run Against Live Gemini Models (Optional)
Copy `.env.example` to `.env` and set `GOOGLE_API_KEY` (or configure `USE_VERTEX_AI=true` with `GCP_PROJECT_ID` and Google Cloud Secret Manager):
```bash
cp .env.example .env
# Edit .env locally (never commit .env)
.venv/bin/python main.py --prompt "Plan a 4-night Kyoto trip from SFO on 2027-04-10 in economy class with a ryokan stay under $2600"
```

Or launch the interactive ADK Web Playground bound strictly to localhost:
```bash
.venv/bin/adk web --host 127.0.0.1 --port 8000 .
```

To run the golden dataset against live Gemini via ADK `AgentEvaluator`:
```bash
.venv/bin/python evals/run_eval_suite.py --live
```

---

## Cloud Deployment (Terraform + ADK CLI / Agent Starter Pack)

### Provision Core GCP Infrastructure with Terraform
```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your GCP project ID and Artifact Registry image URI
terraform init
terraform plan
terraform apply
```
Then add secret versions out-of-band (never commit secret values to Git or Terraform):
```bash
printf '%s' "$YOUR_GEMINI_API_KEY" | gcloud secrets versions add voyage-concierge-gemini-api-key --data-file=-
printf '%s' "$YOUR_CLOUD_SQL_DSN"  | gcloud secrets versions add voyage-concierge-session-db-url --data-file=-
```

### Deploy via Google ADK CLI / Vertex AI Agent Engine
```bash
adk deploy agent_engine \
  --project="$GCP_PROJECT_ID" \
  --region="$GCP_LOCATION" \
  voyage_concierge
```
You can also enhance CI/CD pipelines using Google Cloud's **Agent Starter Pack** (`uvx agent-starter-pack enhance . --deployment-target agent_engine`) or **Google Agents CLI** (`agents-cli`).

---

## Project Structure

```text
voyage-concierge-agent/
├── README.md                              # Architecture, quickstart, and 19-point AgentOps rubric map
├── SPEC.md                                # Behavioral spec & security verification plan
├── LICENSE                                # MIT License
├── Dockerfile                             # Least-privilege non-root container image
├── Makefile                               # Test, eval, readiness, Terraform, and ADK CLI shortcuts
├── pyproject.toml                         # Package metadata and pytest configuration
├── requirements.txt                       # Core and optional Google Cloud dependencies
├── main.py                                # Async ADK Runner & offline readiness CLI entrypoint
├── voyage_concierge/
│   ├── agent.py                           # Multi-agent hierarchy & ADK App assembly
│   ├── config.py                          # Immutable AppSettings
│   ├── model_routing.py                   # Strategic Flash vs. Pro ModelRouter
│   ├── prompts.py                         # Agent Constitutions (persona, constraints, safety laws)
│   ├── schemas.py                         # Strict Pydantic v2 JSON schemas & ToolErrorResponse
│   ├── secrets.py                         # Google Cloud Secret Manager client (fail-closed prod)
│   ├── tools/                             # Research, budget, HITL booking, and preference tools
│   ├── memory/                            # Persistent SQLite/DB session store & async consolidator
│   ├── observability/                     # PII redactor, structlog JSON logging, OTel tracing
│   └── plugins/                           # Safety/Model Armor, Intent/Outcome audit, compaction
├── evals/
│   ├── golden_dataset.evalset.json        # ADK EvalSet golden regression cases
│   ├── eval_config.json                   # ADK EvalConfig criteria thresholds
│   └── run_eval_suite.py                  # Offline deterministic & live AgentEvaluator harness
├── tests/                                 # Comprehensive pytest suite covering all 5 rubric categories
├── infra/terraform/                       # Terraform IaC (APIs, SA, Secret Manager, Cloud SQL, Cloud Run)
└── .github/workflows/ci-eval.yml          # GitHub Actions CI: secret hygiene, pytest, evals, Terraform
```
