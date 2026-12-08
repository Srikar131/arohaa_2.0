"""Paisa-to-paisa internal COGS audit engine (SC-009).

Computes exact 6-layer vendor cost in integer subpaise (1 paisa = 10,000 subpaise) for every
call using the active versioned rate card in ``vendor_rate_cards`` (or the baseline default
rate card when offline), and writes ``call_cogs_audit`` as ``arohha_platform``. Tenants
never have access to this table.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

import asyncpg

logger = logging.getLogger("cogs")

SUBPAISE_PER_PAISA: Final = 10_000
_CACHE_TTL_S: Final = 60.0


@dataclass(frozen=True, slots=True)
class VendorRateCard:
    version: str
    telco_rates_subpaise: Mapping[str, int]
    asr_rates_subpaise_per_sec: Mapping[str, int]
    llm_rates_subpaise_per_1m: Mapping[str, Mapping[str, int]]
    tts_rates_subpaise_per_char: Mapping[str, int]
    infra_worker_subpaise_per_sec: int
    livekit_subpaise_per_min: int
    whatsapp_rates_subpaise: Mapping[str, int]


DEFAULT_RATE_CARD: Final = VendorRateCard(
    version="v2026-11-gcp-sarvam-plivo",
    telco_rates_subpaise={
        "PLIVO_INBOUND": 420_000,
        "PLIVO_OUTBOUND": 420_000,
        "EXOTEL_VSIP_INBOUND": 400_000,
        "EXOTEL_VSIP_OUTBOUND": 400_000,
        "VOBIZ_OUTBOUND": 450_000,
        "TATA_TELE_INBOUND": 250_000,
        "TATA_TELE_OUTBOUND": 250_000,
        "AIRTEL_IQ_INBOUND": 280_000,
        "AIRTEL_IQ_OUTBOUND": 280_000,
        "BYOT": 0,
        "WEBRTC": 0,
    },
    asr_rates_subpaise_per_sec={
        "saaras:v3-realtime": 8_333,
        "saaras:v4": 8_333,
    },
    llm_rates_subpaise_per_1m={
        "gemini-3.5-flash": {"input_uncached": 1_300_000, "input_cached": 325_000, "output": 5_200_000},
        "gemini-3.5-flash-lite": {"input_uncached": 650_000, "input_cached": 162_500, "output": 2_600_000},
        "gemini-live-2.5-flash-native-audio": {
            "input_uncached": 2_500_000,
            "input_cached": 625_000,
            "output": 10_000_000,
        },
        "gemini-2.0-flash-live-preview-04-09": {
            "input_uncached": 2_000_000,
            "input_cached": 500_000,
            "output": 8_000_000,
        },
        "sarvam-m": {"input_uncached": 800_000, "input_cached": 800_000, "output": 2_400_000},
        "sarvam-105b": {"input_uncached": 1_500_000, "input_cached": 1_500_000, "output": 4_500_000},
    },
    tts_rates_subpaise_per_char={
        "sarvam": 1_500,
        "sarvam_v3": 1_500,
        "sarvam_clone": 2_000,
        "cartesia": 3_500,
        "elevenlabs": 4_500,
    },
    infra_worker_subpaise_per_sec=850,
    livekit_subpaise_per_min=50_000,
    whatsapp_rates_subpaise={
        "UTILITY": 150_000,
        "MARKETING": 850_000,
        "AUTHENTICATION": 120_000,
    },
)


@dataclass(frozen=True, slots=True)
class CallUsageMetrics:
    call_id: uuid.UUID
    tenant_id: uuid.UUID
    call_duration_seconds: int
    billed_pulses: int
    retail_revenue_paise: int
    telco_route_key: str  # e.g. PLIVO_INBOUND, PLIVO_OUTBOUND, WEBRTC
    asr_model: str
    asr_audio_seconds: float
    asr_speech_seconds: float
    llm_model_id: str
    llm_input_tokens_uncached: int
    llm_input_tokens_cached: int
    llm_output_tokens: int
    tts_provider: str
    tts_characters: int
    infra_worker_seconds: float
    whatsapp_templates_sent: int = 0
    whatsapp_category: str = "UTILITY"


@dataclass(frozen=True, slots=True)
class CallCogsBreakdown:
    telco_cost_subpaise: int
    asr_cost_subpaise: int
    llm_cost_subpaise: int
    tts_cost_subpaise: int
    infra_cost_subpaise: int
    whatsapp_cost_subpaise: int
    total_cogs_subpaise: int
    telco_pulses: int
    gross_margin_percentage: Decimal
    rate_card_version: str


def calculate_call_cogs(usage: CallUsageMetrics, rate_card: VendorRateCard) -> CallCogsBreakdown:
    """Compute deterministic integer sub-paise COGS across all 6 layers and exact gross margin."""
    duration_s = max(0, int(usage.call_duration_seconds))
    # Telco carriers typically meter in 60-second pulses for PSTN; WebRTC/BYOT are 0.
    is_pstn = usage.telco_route_key not in ("WEBRTC", "BYOT")
    telco_pulses = ((duration_s + 59) // 60) if (is_pstn and duration_s > 0) else 0
    telco_rate_per_min = rate_card.telco_rates_subpaise.get(usage.telco_route_key, 420_000 if is_pstn else 0)
    telco_cost = telco_pulses * telco_rate_per_min

    # ASR: rounded to millisecond precision before multiplying to avoid drift
    asr_ms = max(0, round(usage.asr_audio_seconds * 1000))
    asr_rate_per_sec = rate_card.asr_rates_subpaise_per_sec.get(usage.asr_model, 8_333)
    asr_cost = (asr_ms * asr_rate_per_sec + 500) // 1000

    # LLM: per 1M tokens in integer subpaise
    llm_rates = rate_card.llm_rates_subpaise_per_1m.get(
        usage.llm_model_id, {"input_uncached": 1_300_000, "input_cached": 325_000, "output": 5_200_000}
    )
    uncached = max(0, usage.llm_input_tokens_uncached)
    cached = max(0, usage.llm_input_tokens_cached)
    output = max(0, usage.llm_output_tokens)
    llm_cost = (
        (uncached * llm_rates.get("input_uncached", 0) + 500_000) // 1_000_000
        + (cached * llm_rates.get("input_cached", 0) + 500_000) // 1_000_000
        + (output * llm_rates.get("output", 0) + 500_000) // 1_000_000
    )

    # TTS: per character
    tts_rate = rate_card.tts_rates_subpaise_per_char.get(usage.tts_provider, 1_500)
    tts_cost = max(0, usage.tts_characters) * tts_rate

    # Infra: worker compute seconds + LiveKit SFU minutes (pro-rated to ms)
    worker_ms = max(0, round(usage.infra_worker_seconds * 1000))
    worker_cost = (worker_ms * rate_card.infra_worker_subpaise_per_sec + 500) // 1000
    livekit_cost = (duration_s * rate_card.livekit_subpaise_per_min + 30) // 60
    infra_cost = worker_cost + livekit_cost

    # WhatsApp
    wa_rate = rate_card.whatsapp_rates_subpaise.get(usage.whatsapp_category, 150_000)
    whatsapp_cost = max(0, usage.whatsapp_templates_sent) * wa_rate

    total_cogs = telco_cost + asr_cost + llm_cost + tts_cost + infra_cost + whatsapp_cost

    revenue_subpaise = max(0, usage.retail_revenue_paise) * SUBPAISE_PER_PAISA
    if revenue_subpaise > 0:
        margin_pct = Decimal((revenue_subpaise - total_cogs) * 100) / Decimal(revenue_subpaise)
        margin_pct = max(Decimal("-999.99"), min(Decimal("100.00"), margin_pct.quantize(Decimal("0.01"))))
    elif total_cogs == 0:
        margin_pct = Decimal("0.00")
    else:
        margin_pct = Decimal("-100.00")

    return CallCogsBreakdown(
        telco_cost_subpaise=telco_cost,
        asr_cost_subpaise=asr_cost,
        llm_cost_subpaise=llm_cost,
        tts_cost_subpaise=tts_cost,
        infra_cost_subpaise=infra_cost,
        whatsapp_cost_subpaise=whatsapp_cost,
        total_cogs_subpaise=total_cogs,
        telco_pulses=telco_pulses,
        gross_margin_percentage=margin_pct,
        rate_card_version=rate_card.version,
    )


def _json_map(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        return dict(json.loads(value))
    if isinstance(value, Mapping):
        return dict(value)
    return {}


class CallCogsWriter:
    """Loads the active vendor rate card and records ``call_cogs_audit`` rows as ``arohha_platform``."""

    def __init__(self, platform_database_url: str) -> None:
        self._url = platform_database_url
        self._pool: asyncpg.Pool | None = None
        self._lock = asyncio.Lock()
        self._cached_card: VendorRateCard = DEFAULT_RATE_CARD
        self._cached_at: float = 0.0

    async def _get_pool(self) -> asyncpg.Pool:
        async with self._lock:
            if self._pool is None:
                self._pool = await asyncpg.create_pool(self._url, min_size=0, max_size=2, timeout=10)
            return self._pool

    async def active_rate_card(self) -> VendorRateCard:
        now = time.monotonic()
        if now - self._cached_at < _CACHE_TTL_S:
            return self._cached_card
        try:
            pool = await self._get_pool()
            row = await pool.fetchrow(
                """
                SELECT rate_card_version, telco_rates_subpaise, asr_rates_subpaise_per_sec,
                       llm_rates_subpaise_per_1m, tts_rates_subpaise_per_char,
                       infra_worker_subpaise_per_sec, livekit_subpaise_per_min, whatsapp_rates_subpaise
                FROM vendor_rate_cards
                WHERE is_active
                ORDER BY effective_from DESC
                LIMIT 1
                """
            )
            if row is not None:
                self._cached_card = VendorRateCard(
                    version=str(row["rate_card_version"]),
                    telco_rates_subpaise=_json_map(row["telco_rates_subpaise"]),
                    asr_rates_subpaise_per_sec=_json_map(row["asr_rates_subpaise_per_sec"]),
                    llm_rates_subpaise_per_1m=_json_map(row["llm_rates_subpaise_per_1m"]),
                    tts_rates_subpaise_per_char=_json_map(row["tts_rates_subpaise_per_char"]),
                    infra_worker_subpaise_per_sec=int(row["infra_worker_subpaise_per_sec"]),
                    livekit_subpaise_per_min=int(row["livekit_subpaise_per_min"]),
                    whatsapp_rates_subpaise=_json_map(row["whatsapp_rates_subpaise"]),
                )
            self._cached_at = now
        except (asyncpg.PostgresError, OSError, TimeoutError) as error:
            logger.warning("using default rate card; database read failed: %s", type(error).__name__)
        return self._cached_card

    async def record(self, usage: CallUsageMetrics) -> CallCogsBreakdown | None:
        """Compute and write one call's COGS audit row. Never raises onto the call path."""
        try:
            card = await self.active_rate_card()
            cogs = calculate_call_cogs(usage, card)
            pool = await self._get_pool()
            await pool.execute(
                """
                INSERT INTO call_cogs_audit (
                    call_id, tenant_id, call_duration_seconds, billed_pulses, retail_revenue_paise,
                    telco_cost_subpaise, asr_cost_subpaise, llm_cost_subpaise, tts_cost_subpaise,
                    infra_cost_subpaise, whatsapp_cost_subpaise, total_cogs_subpaise,
                    telco_pulses, asr_audio_seconds, asr_speech_seconds,
                    llm_input_tokens_uncached, llm_input_tokens_cached, llm_output_tokens,
                    llm_model_id, tts_characters, tts_provider, infra_worker_seconds,
                    whatsapp_templates_sent, rate_card_version, gross_margin_percentage
                )
                VALUES (
                    $1, $2, $3, $4, $5,
                    $6, $7, $8, $9,
                    $10, $11, $12,
                    $13, $14, $15,
                    $16, $17, $18,
                    $19, $20, $21, $22,
                    $23, $24, $25
                )
                ON CONFLICT (call_id) DO NOTHING
                """,
                usage.call_id,
                usage.tenant_id,
                max(0, usage.call_duration_seconds),
                max(0, usage.billed_pulses),
                max(0, usage.retail_revenue_paise),
                cogs.telco_cost_subpaise,
                cogs.asr_cost_subpaise,
                cogs.llm_cost_subpaise,
                cogs.tts_cost_subpaise,
                cogs.infra_cost_subpaise,
                cogs.whatsapp_cost_subpaise,
                cogs.total_cogs_subpaise,
                cogs.telco_pulses,
                Decimal(str(round(max(0.0, usage.asr_audio_seconds), 3))),
                Decimal(str(round(max(0.0, usage.asr_speech_seconds), 3))),
                max(0, usage.llm_input_tokens_uncached),
                max(0, usage.llm_input_tokens_cached),
                max(0, usage.llm_output_tokens),
                usage.llm_model_id[:80],
                max(0, usage.tts_characters),
                usage.tts_provider[:40],
                Decimal(str(round(max(0.0, usage.infra_worker_seconds), 3))),
                max(0, usage.whatsapp_templates_sent),
                cogs.rate_card_version[:40],
                cogs.gross_margin_percentage,
            )
            return cogs
        except (asyncpg.PostgresError, OSError, TimeoutError) as error:
            logger.warning("call %s COGS audit was not recorded: %s", usage.call_id, type(error).__name__)
            return None

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
