"""Connections for the billing workers.

The settler and reconciler use the ``arohha_platform`` database role. Configuration comes from
the process environment and is checked at start-up. Values are never logged.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlsplit

import asyncpg
from asyncpg.pool import PoolConnectionProxy
from redis.asyncio.cluster import ClusterNode, RedisCluster

# A connection handed out by a pool or opened directly. Both behave the same here.
type DbConnection = asyncpg.Connection | PoolConnectionProxy

DATABASE_URL_VARIABLE = "BILLING_DATABASE_URL"
REDIS_URL_VARIABLE = "REDIS_CLUSTER_URL"
REMAP_HOST_VARIABLE = "REDIS_CLUSTER_REMAP_HOST"

SOCKET_TIMEOUT_SECONDS = 2
POOL_MAX_SIZE = 4


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    database_url: str
    redis_url: str
    remap_host: str | None


def load_runtime_config() -> RuntimeConfig:
    database_url = os.environ.get(DATABASE_URL_VARIABLE, "")
    redis_url = os.environ.get(REDIS_URL_VARIABLE, "")
    if not database_url:
        raise RuntimeError(f"{DATABASE_URL_VARIABLE} is required (the arohha_platform connection string)")
    if not redis_url:
        raise RuntimeError(f"{REDIS_URL_VARIABLE} is required")
    return RuntimeConfig(
        database_url=database_url,
        redis_url=redis_url,
        remap_host=os.environ.get(REMAP_HOST_VARIABLE) or None,
    )


def create_redis_cluster(config: RuntimeConfig) -> RedisCluster:
    parts = urlsplit(config.redis_url)
    if not parts.hostname or parts.port is None:
        raise RuntimeError(f"{REDIS_URL_VARIABLE} must look like redis://host:port")
    remap_host = config.remap_host

    def remap(address: tuple[str, int]) -> tuple[str, int]:
        return (remap_host or address[0], address[1])

    return RedisCluster(
        startup_nodes=[ClusterNode(parts.hostname, parts.port)],
        decode_responses=True,
        address_remap=remap if remap_host is not None else None,
        socket_timeout=SOCKET_TIMEOUT_SECONDS,
        socket_connect_timeout=SOCKET_TIMEOUT_SECONDS,
    )


async def create_platform_pool(config: RuntimeConfig) -> asyncpg.Pool:
    pool = await asyncpg.create_pool(config.database_url, min_size=1, max_size=POOL_MAX_SIZE)
    if pool is None:
        raise RuntimeError("could not create the database pool")
    return pool
