"""Category 5 tests: Secret Manager fail-closed rules, zero hardcoded keys, IaC presence."""

from __future__ import annotations

import pathlib
import re

import pytest

from voyage_concierge.secrets import SecretManagerClient, SecretNotFoundError

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


class _FakeSecretManagerBackend:
    def __init__(self, values: dict[str, str]) -> None:
        self._values = values

    def access_secret_version(self, secret_name: str, version: str = "latest") -> str:
        if secret_name not in self._values:
            raise KeyError(secret_name)
        return self._values[secret_name]


def test_secret_manager_resolves_backend_first_and_fails_closed_in_prod(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Secret Manager must take priority and production mode must refuse env fallback."""
    monkeypatch.setenv("GOOGLE_API_KEY", "local_dev_env_token_value")

    backend = _FakeSecretManagerBackend(
        {"voyage-concierge-gemini-api-key": "sm_resolved_token_value"}
    )
    prod_client = SecretManagerClient(app_env="production", backend=backend)
    assert prod_client.get_gemini_api_key(required=True) == "sm_resolved_token_value"

    # Production without Secret Manager backend must fail closed even if env var is set.
    prod_missing = SecretManagerClient(app_env="production", backend=None)
    with pytest.raises(SecretNotFoundError):
        prod_missing.get_gemini_api_key(required=True)

    # Local mode permits runtime env var fallback when non-placeholder.
    local_client = SecretManagerClient(app_env="local", backend=None)
    assert local_client.get_gemini_api_key(required=True) == "local_dev_env_token_value"


def test_repository_contains_no_hardcoded_secrets_or_bare_prints() -> None:
    """Static hygiene check verifying zero hardcoded keys and zero print() calls in app code."""
    secret_patterns = (
        re.compile(r"AIza[0-9A-Za-z_-]{35}"),
        re.compile(r"sk-[A-Za-z0-9]{20,}"),
        re.compile(r"ghp_[A-Za-z0-9]{30,}"),
    )
    for py_file in (REPO_ROOT / "voyage_concierge").rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        for pattern in secret_patterns:
            assert not pattern.search(content), f"Potential hardcoded secret in {py_file}"
        assert not re.search(r"^\s*print\s*\(", content, re.MULTILINE), (
            f"Use structured JSON logging instead of print() in {py_file}"
        )


def test_iac_and_cicd_assets_exist_at_repository_root() -> None:
    """Verify Terraform IaC, Dockerfile, CI workflow, and golden eval datasets exist."""
    expected_files = (
        "main.py",
        "Dockerfile",
        "Makefile",
        "pyproject.toml",
        "requirements.txt",
        "infra/terraform/versions.tf",
        "infra/terraform/variables.tf",
        "infra/terraform/main.tf",
        "infra/terraform/outputs.tf",
        "infra/terraform/terraform.tfvars.example",
        ".github/workflows/ci-eval.yml",
        "evals/golden_dataset.evalset.json",
        "evals/eval_config.json",
        "evals/run_eval_suite.py",
    )
    for rel_path in expected_files:
        assert (REPO_ROOT / rel_path).is_file(), f"Missing required root asset: {rel_path}"
