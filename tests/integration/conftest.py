"""Helpers for tests that run against the local Docker stack."""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
LOCAL_STACK_ENV_FILE = REPO_ROOT / "infra" / "docker" / ".env.local-stack"


@pytest.fixture(scope="session")
def local_stack_env() -> dict[str, str]:
    """The stack's generated local credentials. The stack must already be running."""
    if not LOCAL_STACK_ENV_FILE.is_file():
        pytest.fail("the local stack is not running: start it with `corepack pnpm stack:up`")
    values: dict[str, str] = {}
    for line in LOCAL_STACK_ENV_FILE.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            values[key] = value
    return values
