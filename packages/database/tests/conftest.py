"""Fixtures for tests against the real local stack: PostgreSQL 16 and the Redis Cluster.

Start the stack first with `corepack pnpm stack:up data`, then run from this directory:
    uv run --frozen --package arohha-database pytest -m stack -v -s

Every test run applies the migration to a fresh scratch database and drops it afterwards, so
the stack's own arohha_local database is never touched.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import asyncpg
import pytest
import pytest_asyncio
from redis.asyncio.cluster import ClusterNode, RedisCluster
from stack_access import (
    POSTGRES_HOST,
    POSTGRES_PORT,
    REDIS_HOST,
    REDIS_PORT,
    connect_as,
    read_stack_credentials,
    role_password,
)

DATABASE_PACKAGE = Path(__file__).resolve().parents[1]
MIGRATION_FILE = DATABASE_PACKAGE / "migrations" / "001_init_arohha_schema.sql"


@pytest.fixture(scope="session")
def stack_credentials() -> dict[str, str]:
    return read_stack_credentials()


@pytest_asyncio.fixture(scope="session")
async def scratch_database(stack_credentials: dict[str, str]) -> AsyncIterator[str]:
    """A fresh, empty database with the migration applied by the real owner role."""
    name = f"arohha_test_{uuid.uuid4().hex}"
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


@pytest_asyncio.fixture(scope="session")
async def superuser(
    stack_credentials: dict[str, str], scratch_database: str
) -> AsyncIterator[asyncpg.Connection]:
    """The postgres superuser on the scratch database. Used only to seed and inspect."""
    connection = await connect_as(stack_credentials, "postgres", scratch_database)
    yield connection
    await connection.close()


@pytest_asyncio.fixture(scope="session")
async def app_connection(
    stack_credentials: dict[str, str], scratch_database: str
) -> AsyncIterator[asyncpg.Connection]:
    connection = await connect_as(stack_credentials, "arohha_app", scratch_database)
    yield connection
    await connection.close()


@pytest_asyncio.fixture(scope="session")
async def platform_connection(
    stack_credentials: dict[str, str], scratch_database: str
) -> AsyncIterator[asyncpg.Connection]:
    connection = await connect_as(stack_credentials, "arohha_platform", scratch_database)
    yield connection
    await connection.close()


@pytest_asyncio.fixture(scope="session")
async def owner_connection(
    stack_credentials: dict[str, str], scratch_database: str
) -> AsyncIterator[asyncpg.Connection]:
    connection = await connect_as(stack_credentials, "arohha_owner", scratch_database)
    yield connection
    await connection.close()


@pytest_asyncio.fixture(scope="session")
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
        max_size=4,
    )
    assert pool is not None
    yield pool
    await pool.close()


def _remap_to_loopback(address: tuple[str, int]) -> tuple[str, int]:
    """The cluster announces Docker-internal addresses. From the host, use the published port."""
    return (REDIS_HOST, address[1])


@pytest_asyncio.fixture(scope="session")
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
def billing_scripts(cluster: RedisCluster) -> Any:
    from billing.scripts import BillingScripts

    return BillingScripts(cluster)
