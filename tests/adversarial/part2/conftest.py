"""Fixtures for the Red-Team Part 2 attacks: real PostgreSQL 16 and the real Redis Cluster.

Run from the repository root, with the stack's credentials file in the environment:

    AROHHA_STACK_ENV_FILE="D:/arohaa 2.0 ai/infra/docker/.env.local-stack" \
        uv run --frozen --package arohha-api-gateway pytest tests/adversarial/part2 -m stack -q -p no:cacheprovider

Each run applies the migration to a fresh scratch database and drops it afterwards. Redis keys are
tracked per test and deleted afterwards, never with FLUSHALL: the cluster is shared with other work.
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = Path(__file__).resolve().parents[3]
DATABASE_PACKAGE = REPO_ROOT / "packages" / "database"
DATABASE_TESTS = DATABASE_PACKAGE / "tests"
API_GATEWAY = REPO_ROOT / "apps" / "api-gateway"
for extra_path in (HERE, DATABASE_PACKAGE, DATABASE_TESTS, API_GATEWAY):
    if str(extra_path) not in sys.path:
        sys.path.insert(0, str(extra_path))

import asyncpg  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from part2_support import Tracked, drop_tracked  # noqa: E402
from redis.asyncio.cluster import ClusterNode, RedisCluster  # noqa: E402
from stack_access import (  # noqa: E402
    POSTGRES_HOST,
    POSTGRES_PORT,
    REDIS_HOST,
    REDIS_PORT,
    connect_as,
    read_stack_credentials,
    role_password,
)

MIGRATION_FILE = DATABASE_PACKAGE / "migrations" / "001_init_arohha_schema.sql"


@pytest.fixture(scope="session")
def stack_credentials() -> dict[str, str]:
    return read_stack_credentials()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def scratch_database(stack_credentials: dict[str, str]) -> AsyncIterator[str]:
    """A fresh database with the worktree's own migration applied by the real owner role."""
    name = f"arohha_rt2_{uuid.uuid4().hex}"
    admin = await connect_as(stack_credentials, "postgres", "postgres")
    try:
        await admin.execute(f'CREATE DATABASE "{name}" OWNER arohha_owner')
        await admin.execute(f'REVOKE ALL ON DATABASE "{name}" FROM PUBLIC')
        await admin.execute(
            f'GRANT CONNECT ON DATABASE "{name}" TO arohha_owner, arohha_app, arohha_platform'
        )
    finally:
        await admin.close()

    owner = await connect_as(stack_credentials, "arohha_owner", name)
    try:
        await owner.execute(MIGRATION_FILE.read_text(encoding="utf-8"))
    finally:
        await owner.close()

    yield name

    admin = await connect_as(stack_credentials, "postgres", "postgres")
    try:
        await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
    finally:
        await admin.close()


async def _connection(credentials: dict[str, str], role: str, database: str) -> asyncpg.Connection:
    return await connect_as(credentials, role, database)


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def superuser(
    stack_credentials: dict[str, str], scratch_database: str
) -> AsyncIterator[asyncpg.Connection]:
    connection = await _connection(stack_credentials, "postgres", scratch_database)
    yield connection
    await connection.close()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def app_connection(
    stack_credentials: dict[str, str], scratch_database: str
) -> AsyncIterator[asyncpg.Connection]:
    connection = await _connection(stack_credentials, "arohha_app", scratch_database)
    yield connection
    await connection.close()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def platform_connection(
    stack_credentials: dict[str, str], scratch_database: str
) -> AsyncIterator[asyncpg.Connection]:
    connection = await _connection(stack_credentials, "arohha_platform", scratch_database)
    yield connection
    await connection.close()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def owner_connection(
    stack_credentials: dict[str, str], scratch_database: str
) -> AsyncIterator[asyncpg.Connection]:
    connection = await _connection(stack_credentials, "arohha_owner", scratch_database)
    yield connection
    await connection.close()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def platform_pool(
    stack_credentials: dict[str, str], scratch_database: str
) -> AsyncIterator[asyncpg.Pool]:
    pool = await asyncpg.create_pool(
        host=POSTGRES_HOST,
        port=POSTGRES_PORT,
        user="arohha_platform",
        password=role_password(stack_credentials, "arohha_platform"),
        database=scratch_database,
        min_size=1,
        max_size=6,
    )
    assert pool is not None
    yield pool
    await pool.close()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def app_pool(stack_credentials: dict[str, str], scratch_database: str) -> AsyncIterator[asyncpg.Pool]:
    pool = await asyncpg.create_pool(
        host=POSTGRES_HOST,
        port=POSTGRES_PORT,
        user="arohha_app",
        password=role_password(stack_credentials, "arohha_app"),
        database=scratch_database,
        min_size=1,
        max_size=4,
    )
    assert pool is not None
    yield pool
    await pool.close()


def _remap_to_loopback(address: tuple[str, int]) -> tuple[str, int]:
    """The cluster announces Docker-internal addresses. From the host, use the published port."""
    return (REDIS_HOST, address[1])


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def cluster() -> AsyncIterator[RedisCluster]:
    client = RedisCluster(
        startup_nodes=[ClusterNode(REDIS_HOST, REDIS_PORT)],
        address_remap=_remap_to_loopback,
        decode_responses=True,
        socket_timeout=15,
        socket_connect_timeout=5,
        max_connections=128,
    )
    await client.initialize()
    yield client
    await client.aclose()


@pytest.fixture(scope="session")
def scripts(cluster: RedisCluster) -> Any:
    from billing.scripts import BillingScripts

    return BillingScripts(cluster)


@pytest_asyncio.fixture(loop_scope="session")
async def redis_tracker(cluster: RedisCluster) -> AsyncIterator[Callable[..., Tracked]]:
    """Register a tenant's Redis keys here. Everything registered is deleted when the test ends."""
    created: list[Tracked] = []

    def track(tenant: str, *, calls: tuple[str, ...] = (), events: tuple[str, ...] = ()) -> Tracked:
        tracked = Tracked(tenant=tenant, call_ids=set(calls), credit_events=set(events))
        created.append(tracked)
        return tracked

    yield track
    await drop_tracked(cluster, created)
