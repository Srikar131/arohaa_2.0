"""Where the local stack is and how to log in to it. Passwords are never printed."""

from __future__ import annotations

import os
from pathlib import Path

import asyncpg
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_STACK_ENV_FILE = REPO_ROOT / "infra" / "docker" / ".env.local-stack"

POSTGRES_HOST = os.environ.get("AROHHA_TEST_POSTGRES_HOST", "127.0.0.1")
POSTGRES_PORT = int(os.environ.get("AROHHA_TEST_POSTGRES_PORT", "5432"))
REDIS_HOST = os.environ.get("AROHHA_TEST_REDIS_HOST", "127.0.0.1")
REDIS_PORT = int(os.environ.get("AROHHA_TEST_REDIS_PORT", "7001"))


def read_stack_credentials() -> dict[str, str]:
    path = Path(os.environ.get("AROHHA_STACK_ENV_FILE", str(DEFAULT_STACK_ENV_FILE)))
    if not path.is_file():
        pytest.fail(
            f"no local stack credentials at {path}. Start the stack with `corepack pnpm stack:up data`, "
            "or set AROHHA_STACK_ENV_FILE to the file in the main checkout."
        )
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            values[key] = value
    return values


def role_password(credentials: dict[str, str], role: str) -> str:
    variable = {
        "postgres": "POSTGRES_PASSWORD",
        "arohha_owner": "AROHHA_OWNER_DB_PASSWORD",
        "arohha_app": "AROHHA_APP_DB_PASSWORD",
        "arohha_platform": "AROHHA_PLATFORM_DB_PASSWORD",
    }[role]
    return credentials[variable]


async def connect_as(credentials: dict[str, str], role: str, database: str) -> asyncpg.Connection:
    connection: asyncpg.Connection = await asyncpg.connect(
        host=POSTGRES_HOST,
        port=POSTGRES_PORT,
        user=role,
        password=role_password(credentials, role),
        database=database,
        timeout=15,
    )
    return connection
