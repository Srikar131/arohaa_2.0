"""Multi-carrier SIP trunk inventory, Least-Cost Routing (LCR), CPS pacing, and failover.

Reads active trunks from ``sip_trunks`` (via ``arohha_platform``) and supplements them with
the environment's Plivo settings when configured. Enforces per-trunk concurrent channel limits,
token-bucket CPS pacing for high-throughput outbound bursts (600+ calls/3 min), and automatic
failover to backup trunks on carrier failure.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Final

import asyncpg
from settings import Settings

logger = logging.getLogger("trunks")

_CACHE_TTL_S: Final = 60.0


@dataclass(slots=True)
class TrunkSpec:
    trunk_id: str
    name: str
    provider: str  # PLIVO, EXOTEL_VSIP, VOBIZ, TATA_TELE, AIRTEL_IQ, BYOT
    direction: str  # INBOUND, OUTBOUND, BOTH
    sip_address: str
    livekit_trunk_id: str | None
    auth_username: str | None
    auth_password: str | None
    max_concurrent_channels: int
    max_cps: int
    cost_per_minute_subpaise: int
    priority: int
    tenant_id: uuid.UUID | None = None
    health_status: str = "HEALTHY"


class _TokenBucket:
    """Async per-trunk calls-per-second rate pacer."""

    def __init__(self, cps: int) -> None:
        self._rate = float(max(1, cps))
        self._capacity = float(max(1, cps))
        self._tokens = float(max(1, cps))
        self._updated = time.monotonic()
        self._lock = asyncio.Lock()

    def reconfigure(self, cps: int) -> None:
        self._rate = float(max(1, cps))
        self._capacity = float(max(1, cps))
        self._tokens = min(self._tokens, self._capacity)

    async def acquire(self) -> None:
        while True:
            async with self._lock:
                now = time.monotonic()
                elapsed = max(0.0, now - self._updated)
                self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
                self._updated = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return
                wait_s = (1.0 - self._tokens) / self._rate
            await asyncio.sleep(min(wait_s, 0.25))


class TrunkManager:
    """LCR outbound selector, concurrency tracker, and CPS pacer across carriers."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._pool: asyncpg.Pool | None = None
        self._pool_lock = asyncio.Lock()
        self._trunks: list[TrunkSpec] = []
        self._loaded_at = 0.0
        self._active_channels: dict[str, int] = {}
        self._buckets: dict[str, _TokenBucket] = {}
        self._degraded_until: dict[str, float] = {}

    async def _get_pool(self) -> asyncpg.Pool | None:
        if self._settings.billing_database_url is None:
            return None
        async with self._pool_lock:
            if self._pool is None:
                self._pool = await asyncpg.create_pool(
                    self._settings.billing_database_url.get_secret_value(),
                    min_size=0,
                    max_size=2,
                    timeout=10,
                )
            return self._pool

    def _env_fallback_trunks(self) -> list[TrunkSpec]:
        s = self._settings
        if not (
            s.phone_number_e164
            and s.plivo_outbound_address
            and s.plivo_outbound_username
            and s.plivo_outbound_password
        ):
            return []
        return [
            TrunkSpec(
                trunk_id="env-plivo-outbound",
                name="arohha-plivo-outbound",
                provider="PLIVO",
                direction="OUTBOUND",
                sip_address=s.plivo_outbound_address,
                livekit_trunk_id=None,
                auth_username=s.plivo_outbound_username,
                auth_password=s.plivo_outbound_password.get_secret_value(),
                max_concurrent_channels=60,
                max_cps=10,
                cost_per_minute_subpaise=420_000,
                priority=100,
            )
        ]

    async def load_trunks(self, *, force: bool = False) -> list[TrunkSpec]:
        now = time.monotonic()
        if not force and self._trunks and now - self._loaded_at < _CACHE_TTL_S:
            return self._trunks

        loaded: list[TrunkSpec] = []
        pool = await self._get_pool()
        if pool is not None:
            try:
                rows = await pool.fetch(
                    """
                    SELECT trunk_id, name, provider, direction, sip_address, livekit_trunk_id,
                           auth_username, max_concurrent_channels, max_cps,
                           cost_per_minute_subpaise, priority, tenant_id, health_status
                    FROM sip_trunks
                    WHERE is_active AND health_status <> 'DISABLED'
                    ORDER BY priority ASC, cost_per_minute_subpaise ASC
                    """
                )
                for row in rows:
                    tid = str(row["trunk_id"])
                    loaded.append(
                        TrunkSpec(
                            trunk_id=tid,
                            name=str(row["name"]),
                            provider=str(row["provider"]),
                            direction=str(row["direction"]),
                            sip_address=str(row["sip_address"]),
                            livekit_trunk_id=row["livekit_trunk_id"],
                            auth_username=row["auth_username"],
                            auth_password=(
                                self._settings.plivo_outbound_password.get_secret_value()
                                if row["provider"] == "PLIVO" and self._settings.plivo_outbound_password
                                else None
                            ),
                            max_concurrent_channels=int(row["max_concurrent_channels"]),
                            max_cps=int(row["max_cps"]),
                            cost_per_minute_subpaise=int(row["cost_per_minute_subpaise"]),
                            priority=int(row["priority"]),
                            tenant_id=uuid.UUID(str(row["tenant_id"])) if row["tenant_id"] else None,
                            health_status=str(row["health_status"]),
                        )
                    )
            except (asyncpg.PostgresError, OSError, TimeoutError) as error:
                logger.warning("using env trunk fallback; sip_trunks read failed: %s", type(error).__name__)

        if not loaded:
            loaded = self._env_fallback_trunks()

        for spec in loaded:
            if spec.trunk_id not in self._buckets:
                self._buckets[spec.trunk_id] = _TokenBucket(spec.max_cps)
            else:
                self._buckets[spec.trunk_id].reconfigure(spec.max_cps)

        self._trunks = loaded
        self._loaded_at = now
        return loaded

    def candidates_for_outbound(self, tenant_id: uuid.UUID | None = None) -> list[TrunkSpec]:
        """Return healthy outbound trunks ordered by tenant BYOT affinity, priority, then LCR cost."""
        now = time.monotonic()
        eligible: list[TrunkSpec] = []
        for spec in self._trunks:
            if spec.direction not in ("OUTBOUND", "BOTH"):
                continue
            if spec.tenant_id is not None and spec.tenant_id != tenant_id:
                continue
            if self._active_channels.get(spec.trunk_id, 0) >= spec.max_concurrent_channels:
                continue
            degraded_until = self._degraded_until.get(spec.trunk_id, 0.0)
            if degraded_until > now:
                continue
            eligible.append(spec)

        # Tenant-owned BYOT trunks first, then priority, then lowest cost per minute
        eligible.sort(
            key=lambda s: (
                0 if (tenant_id is not None and s.tenant_id == tenant_id) else 1,
                0 if s.health_status == "HEALTHY" else 1,
                s.priority,
                s.cost_per_minute_subpaise,
            )
        )
        return eligible

    async def acquire_outbound(self, trunk: TrunkSpec) -> None:
        bucket = self._buckets.setdefault(trunk.trunk_id, _TokenBucket(trunk.max_cps))
        await bucket.acquire()
        self._active_channels[trunk.trunk_id] = self._active_channels.get(trunk.trunk_id, 0) + 1

    def release_outbound(self, trunk: TrunkSpec) -> None:
        current = self._active_channels.get(trunk.trunk_id, 0)
        if current > 1:
            self._active_channels[trunk.trunk_id] = current - 1
        else:
            self._active_channels.pop(trunk.trunk_id, None)

    def mark_failed(self, trunk: TrunkSpec, *, cooldown_seconds: float = 30.0) -> None:
        self._degraded_until[trunk.trunk_id] = time.monotonic() + cooldown_seconds
        logger.warning("trunk %s (%s) placed on %.0fs cooldown", trunk.name, trunk.provider, cooldown_seconds)

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
