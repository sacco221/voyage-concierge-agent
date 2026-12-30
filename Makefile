.PHONY: install test eval readiness tf-fmt tf-validate adk-web deploy-agent-engine

PYTHON ?= .venv/bin/python
PYTEST ?= .venv/bin/pytest

install:
	uv venv --python 3.13 .venv
	uv pip install --python $(PYTHON) -r requirements.txt

test:
	$(PYTEST) tests/

eval:
	$(PYTHON) evals/run_eval_suite.py

readiness:
	$(PYTHON) main.py --check-readiness

tf-fmt:
	terraform -chdir=infra/terraform fmt -check -recursive

tf-validate:
	terraform -chdir=infra/terraform init -backend=false && terraform -chdir=infra/terraform validate

# Launch local ADK Web UI (binds strictly to 127.0.0.1 for security)
adk-web:
	.venv/bin/adk web --host 127.0.0.1 --port 8000 .

# Example deployment via Google ADK CLI / Agent Starter Pack workflow
deploy-agent-engine:
	@echo "Deploy to Vertex AI Agent Engine using ADK CLI or Google Agents CLI:"
	@echo "  adk deploy agent_engine --project=\$$GCP_PROJECT_ID --region=\$$GCP_LOCATION voyage_concierge"
	@echo "Or scaffold CI/CD with Agent Starter Pack:"
	@echo "  uvx agent-starter-pack enhance . --deployment-target agent_engine"
