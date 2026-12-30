"""Command-line entrypoint for running Voyage Concierge Agent with full AgentOps stack.

Usage:
    python main.py --prompt "Plan a 4-night Kyoto trip from SFO on 2027-04-10 under $2500"
    python main.py --check-readiness
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from dotenv import load_dotenv
from google.genai import types

from voyage_concierge.agent import build_runner
from voyage_concierge.config import AppSettings
from voyage_concierge.observability.logging import (
    configure_structured_logging,
    get_logger,
)
from voyage_concierge.observability.tracing import configure_tracing, trace_span
from voyage_concierge.secrets import SecretManagerClient


async def run_single_turn(
    *,
    prompt: str,
    traveler_id: str,
    session_id: str,
) -> str:
    """Execute one end-to-end turn through the ADK Runner with tracing and async memory."""
    secret_client = SecretManagerClient()
    settings = AppSettings.load(secret_client=secret_client)

    # Inject Gemini API key into runtime env strictly from Secret Manager / local env.
    api_key = secret_client.get_gemini_api_key(required=not settings.use_vertex_ai)
    if api_key and not os.getenv("GOOGLE_API_KEY"):
        os.environ["GOOGLE_API_KEY"] = api_key

    runner, memory_manager = build_runner(settings=settings, configure_observability=True)
    logger = get_logger("voyage_concierge.main")

    user_message = types.Content(
        role="user",
        parts=[types.Part.from_text(text=prompt)],
    )

    final_chunks: list[str] = []
    with trace_span(
        "voyage_concierge.cli_turn",
        attributes={"traveler.id": traveler_id, "session.id": session_id},
    ):
        async for event in runner.run_async(
            user_id=traveler_id,
            session_id=session_id,
            new_message=user_message,
        ):
            content = getattr(event, "content", None)
            for part in getattr(content, "parts", None) or []:
                if getattr(part, "text", None):
                    final_chunks.append(str(part.text))

    # Allow non-blocking background memory tasks to flush cleanly before CLI exit.
    await memory_manager.flush(timeout_s=5.0)
    logger.info(
        "cli_turn_finished",
        traveler_id=traveler_id,
        session_id=session_id,
        response_chars=sum(len(chunk) for chunk in final_chunks),
    )
    return "\n".join(final_chunks)


def run_readiness_check() -> dict[str, object]:
    """Validate configuration, secret resolution metadata, and ADK app wiring offline."""
    secret_client = SecretManagerClient()
    settings = AppSettings.load(secret_client=secret_client)
    configure_tracing(
        service_name=settings.otel_service_name,
        exporter_mode=settings.otel_exporter_mode,
    )
    configure_structured_logging(level=settings.log_level)
    logger = get_logger("voyage_concierge.readiness")

    key_status = secret_client.check_secret_availability(
        secret_name=os.getenv(
            "GEMINI_API_KEY_SECRET_NAME", "voyage-concierge-gemini-api-key"
        ),
        env_var="GOOGLE_API_KEY",
    )
    runner, _ = build_runner(settings=settings, configure_observability=False)
    report: dict[str, object] = {
        "status": "ready",
        "app_name": runner.app_name,
        "app_env": settings.app_env,
        "fast_model": settings.fast_model_name,
        "reasoning_model": settings.reasoning_model_name,
        "session_backend": settings.session_db_url.split("://", 1)[0],
        "gemini_key_present": key_status.present,
        "gemini_key_source": key_status.source,
    }
    logger.info("readiness_check_completed", **report)
    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Voyage Concierge Agent — Multi-Agent ADK Travel Concierge"
    )
    parser.add_argument(
        "--prompt",
        type=str,
        default="",
        help="Travel planning or booking prompt to execute.",
    )
    parser.add_argument(
        "--traveler-id",
        type=str,
        default="traveler_demo_01",
        help="Opaque synthetic traveler identifier.",
    )
    parser.add_argument(
        "--session-id",
        type=str,
        default="session_demo_01",
        help="Persistent session identifier.",
    )
    parser.add_argument(
        "--check-readiness",
        action="store_true",
        help="Run offline readiness check without calling external LLM APIs.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint returning POSIX exit code."""
    load_dotenv()
    args = parse_args(argv)

    if args.check_readiness or not args.prompt:
        report = run_readiness_check()
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
        return 0

    output = asyncio.run(
        run_single_turn(
            prompt=args.prompt,
            traveler_id=args.traveler_id,
            session_id=args.session_id,
        )
    )
    sys.stdout.write(output + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
