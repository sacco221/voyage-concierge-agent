# Production container image for Cloud Run / Vertex AI Agent Runtime
FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_ENV=production

WORKDIR /app

# Create a non-root user for least-privilege container execution
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser

COPY requirements.txt pyproject.toml ./
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY voyage_concierge/ ./voyage_concierge/
COPY evals/ ./evals/
COPY main.py ./

RUN mkdir -p /app/data && chown -R appuser:appgroup /app
USER appuser

# Default command runs readiness verification; override with ADK API server in Cloud Run
ENTRYPOINT ["python", "main.py"]
CMD ["--check-readiness"]
