"""Readiness checks for the services the gateway depends on.

Each check runs under its own timeout and reports its own result, so a slow or failing
dependency is named in the readiness response. Failures are reported by exception class
only: error messages can contain connection strings, which must never reach a response.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol

import asyncpg
from redis.asyncio.cluster import RedisCluster

from settings import Settings

logger = logging.getLogger(__name__)

CHECK_TIMEOUT_SECONDS = 1.0


@dataclass(frozen=True, slots=True)
class CheckResult:
    status: str  # "ok", "failed" or "timeout"
    latency_ms: float
    detail: dict[str, Any]

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def to_json(self) -> dict[str, Any]:
        return {"status": self.status, "latency_ms": self.latency_ms, **self.detail}


class DependencyProbe(Protocol):
    name: str

    async def check(self) -> dict[str, Any]:
        """Return details on success. Raise on failure."""

    async def aclose(self) -> None:
        """Release connections when the application stops."""


async def run_check(probe: DependencyProbe, timeout_seconds: float = CHECK_TIMEOUT_SECONDS) -> CheckResult:
    started = time.perf_counter()
    try:
        async with asyncio.timeout(timeout_seconds):
            detail = await probe.check()
    except TimeoutError:
        logger.warning("readiness check timed out: %s", probe.name)
        return CheckResult("timeout", _elapsed_ms(started), {"error": "timeout"})
    except Exception as exc:
        logger.warning("readiness check failed: %s: %s", probe.name, type(exc).__name__)
        return CheckResult("failed", _elapsed_ms(started), {"error": type(exc).__name__})
    return CheckResult("ok", _elapsed_ms(started), detail)


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)


class PostgresProbe:
    """Confirms PostgreSQL is answering, through the pool the service itself uses."""

    name = "postgresql"

    def __init__(self, database_url: str, max_size: int) -> None:
        self._database_url = database_url
        self._max_size = max_size
        self._pool: asyncpg.Pool | None = None
        self._create_lock = asyncio.Lock()

    async def _get_pool(self) -> asyncpg.Pool:
        async with self._create_lock:
            if self._pool is None:
                # min_size=0 opens no connections here, so the gateway can start, answer
                # /healthz and report the failure even while PostgreSQL is down.
                self._pool = await asyncpg.create_pool(
                    self._database_url,
                    min_size=0,
                    max_size=self._max_size,
                    max_inactive_connection_lifetime=30.0,
                )
            return self._pool

    async def check(self) -> dict[str, Any]:
        pool = await self._get_pool()
        async with pool.acquire() as connection:
            version = await connection.fetchval("SELECT current_setting('server_version')")
        return {"server_version": str(version)}

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None


class ClusterNotHealthyError(RuntimeError):
    """The cluster answered but reports that it cannot serve all slots."""


class RedisClusterProbe:
    """Confirms the whole Redis Cluster is usable, not just one reachable node."""

    name = "redis_cluster"

    def __init__(self, redis_url: str, remap_host: str | None, timeout_seconds: float) -> None:
        self._redis_url = redis_url
        self._remap_host = remap_host
        self._timeout_seconds = timeout_seconds
        self._client: RedisCluster | None = None
        self._closing: set[asyncio.Task[None]] = set()

    def _remap_address(self, address: tuple[str, int]) -> tuple[str, int]:
        return (self._remap_host or address[0], address[1])

    async def _connect(self) -> RedisCluster:
        client = RedisCluster.from_url(
            self._redis_url,
            decode_responses=True,
            socket_connect_timeout=self._timeout_seconds,
            socket_timeout=self._timeout_seconds,
            address_remap=self._remap_address if self._remap_host else None,
        )
        await client.initialize()
        self._client = client
        return client

    async def check(self) -> dict[str, Any]:
        try:
            client = self._client if self._client is not None else await self._connect()
            info = await client.cluster_info(target_nodes=RedisCluster.RANDOM)
            state = str(info.get("cluster_state"))
            slots_assigned = int(info.get("cluster_slots_assigned", 0))
            known_nodes = int(info.get("cluster_known_nodes", 0))
            if state != "ok" or slots_assigned != 16384:
                raise ClusterNotHealthyError(state)
            await client.ping(target_nodes=RedisCluster.ALL_NODES)
        except BaseException:
            # Includes the cancellation from the timeout in run_check. Drop the client so the
            # next check reconnects rather than reusing connections in an unknown state.
            self._discard_client()
            raise
        return {
            "cluster_state": state,
            "cluster_slots_assigned": slots_assigned,
            "cluster_known_nodes": known_nodes,
        }

    def _discard_client(self) -> None:
        client, self._client = self._client, None
        if client is None:
            return
        task = asyncio.ensure_future(_close_quietly(client))
        self._closing.add(task)
        task.add_done_callback(self._closing.discard)

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await _close_quietly(client)
        if self._closing:
            await asyncio.gather(*self._closing, return_exceptions=True)


async def _close_quietly(client: RedisCluster) -> None:
    try:
        await client.aclose()
    except Exception as exc:
        logger.debug("closing a Redis Cluster client failed: %s", type(exc).__name__)


def default_probes(settings: Settings) -> list[DependencyProbe]:
    return [
        PostgresProbe(settings.database_url.get_secret_value(), settings.database_pool_max_size),
        RedisClusterProbe(
            settings.redis_cluster_url.get_secret_value(),
            settings.redis_cluster_remap_host,
            CHECK_TIMEOUT_SECONDS,
        ),
    ]


async def check_all(
    probes: Iterable[DependencyProbe], timeout_seconds: float = CHECK_TIMEOUT_SECONDS
) -> dict[str, CheckResult]:
    probe_list = list(probes)
    results = await asyncio.gather(*(run_check(probe, timeout_seconds) for probe in probe_list))
    return {probe.name: result for probe, result in zip(probe_list, results, strict=True)}
