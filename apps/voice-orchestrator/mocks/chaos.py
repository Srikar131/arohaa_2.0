"""Delays and failures for mock adapters, for chaos testing. MOCK_PROVIDER_NOT_FOR_PROD.

Every mock adapter takes a ``ChaosProfile``. Delays use real time so latency measurements and
timeout tests behave as they would against a slow vendor. Failures raise the same
``ProviderError`` subclasses a real adapter raises, so the circuit-breaker code path is exercised
for real. ``lose_ack_next`` makes an operation take effect and then report failure, which is how
at-least-once retries and duplicates are tested. This file is the same in both apps.
"""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass, field
from typing import Literal

from arohha_contracts.providers import (
    ProviderError,
    ProviderRateLimitedError,
    ProviderRejectedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

FailureKind = Literal["unavailable", "rate_limited", "timeout", "rejected"]


@dataclass(slots=True)
class ChaosProfile:
    """What goes wrong with this adapter. Everything defaults to no chaos at all."""

    latency_ms: float = 0.0
    jitter_ms: float = 0.0
    inter_chunk_ms: float = 0.0
    failure_rate: float = 0.0
    fail_next: int = 0
    failure_kind: FailureKind = "unavailable"
    failure_vendor_code: int | str | None = 503
    stream_break_after_chunks: int | None = None
    lose_ack_next: int = 0
    seed: int | None = None
    calls: list[str] = field(default_factory=list)
    _random: random.Random = field(init=False, repr=False)

    def __post_init__(self) -> None:
        # Fault injection only, never security: a seeded generator keeps runs reproducible.
        self._random = random.Random(self.seed)  # noqa: S311

    def _failure(self, operation: str, *, stage: str = "before the call") -> ProviderError:
        message = f"chaos: simulated {self.failure_kind} failure {stage}: {operation}"
        if self.failure_kind == "rate_limited":
            return ProviderRateLimitedError(message, vendor_code=self.failure_vendor_code)
        if self.failure_kind == "timeout":
            return ProviderTimeoutError(message, vendor_code=self.failure_vendor_code)
        if self.failure_kind == "rejected":
            return ProviderRejectedError(message, vendor_code=self.failure_vendor_code)
        return ProviderUnavailableError(message, vendor_code=self.failure_vendor_code)

    def _should_fail(self) -> bool:
        if self.fail_next > 0:
            self.fail_next -= 1
            return True
        return self.failure_rate > 0.0 and self._random.random() < self.failure_rate

    async def _delay(self, milliseconds: float) -> None:
        if milliseconds > 0:
            await asyncio.sleep(milliseconds / 1000.0)

    async def before_call(self, operation: str) -> None:
        """Apply latency and maybe fail, before the mock does any work."""
        self.calls.append(operation)
        extra = self._random.uniform(0.0, self.jitter_ms) if self.jitter_ms > 0 else 0.0
        await self._delay(self.latency_ms + extra)
        if self._should_fail():
            raise self._failure(operation)

    def after_effect(self, operation: str) -> None:
        """The operation succeeded but the caller is told it did not (a lost acknowledgement)."""
        if self.lose_ack_next > 0:
            self.lose_ack_next -= 1
            raise ProviderTimeoutError(
                f"chaos: acknowledgement lost after the effect of {operation}", vendor_code="ack_lost"
            )

    async def before_chunk(self, operation: str, chunk_index: int) -> None:
        """Apply stream gaps and mid-stream drops before chunk ``chunk_index`` (zero-based)."""
        if chunk_index > 0:
            await self._delay(self.inter_chunk_ms)
        if self.stream_break_after_chunks is not None and chunk_index >= self.stream_break_after_chunks:
            raise self._failure(operation, stage=f"mid-stream after {chunk_index} chunks")
