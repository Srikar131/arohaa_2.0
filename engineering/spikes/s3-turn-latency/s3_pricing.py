"""List prices for the S3 and S5 spikes, and the one way this spike builds a spend guard (FR-11).

Every paid call goes through `SpendGuard`. Prices are official list prices, read from the sources quoted on
each card and recorded in `engineering/vendor-check/02-speech.md` and `06-infra-cost.md`:

    * Sarvam STT: pay as you go, Rs 0.49 per minute, billed per second, rounded up.
    * Sarvam Bulbul v4 Flash: the standard pay-as-you-go price of Rs 2.00 per 1,000 characters is used. The
      temporary 50% offer ending 2026-11-12 is not assumed, because it can only make a run cheaper.
    * Cartesia: $65 per 1M credits, one credit per character. This is the highest listed overage rate (Pro
      plan), used because the founder's plan is not recorded in the repo.

The guard refuses to start unless `AROHHA_SPEND_LEDGER` is set to an absolute path. Without that, a run from a
git worktree would write to a private ledger and escape the Phase 0 total.
"""

from __future__ import annotations

import math
import os
from decimal import Decimal
from pathlib import Path
from typing import Final

import _s3_bootstrap  # noqa: F401
from s2_config import MODELS as S2_GEMINI_MODELS
from s3_config import SPIKE_LIMIT_INR, SPIKE_NAME, TTS_MODEL_CARTESIA, TTS_MODEL_SARVAM, spend_guard

VENDOR_SARVAM: Final = "sarvam"
VENDOR_CARTESIA: Final = "cartesia"

UNIT_AUDIO_SECONDS: Final = "audio_seconds"
UNIT_CHARACTERS: Final = "characters"

ASR_MODEL_PRICED: Final = ("saaras:v3-realtime", "saaras:v4", "saaras:v3")

_RUPEES_PER_ASR_SECOND: Final = Decimal("0.49") / Decimal(60)
_RUPEES_PER_BULBUL_CHAR: Final = Decimal("2.00") / Decimal(1000)
_USD_PER_CARTESIA_CHAR: Final = Decimal("65") / Decimal(1_000_000)

_SARVAM_ASR_SOURCE: Final = (
    "https://www.sarvam.ai/api-pricing, pay as you go, Rs 0.49/min billed per second rounded up, "
    "checked 2026-11-08; recorded in engineering/vendor-check/02-speech.md Q5"
)
_SARVAM_TTS_SOURCE: Final = (
    "https://www.sarvam.ai/api-pricing, Bulbul v4 Flash pay as you go, standard Rs 2.00 per 1,000 characters "
    "(the 50% offer ending 2026-11-12 is not assumed), checked 2026-11-08; vendor-check/02-speech.md Q5"
)
_CARTESIA_SOURCE: Final = (
    "https://cartesia.ai/pricing, $65 per 1M credits on Pro overage (highest listed rate), "
    "1 credit per character, checked 2026-11-08; vendor-check/02-speech.md Q6"
)


def build_price_book() -> spend_guard.PriceBook:
    """Gemini cards from the shared guard, plus Sarvam STT, Sarvam TTS and Cartesia TTS."""
    gemini_cards = [
        spend_guard.GEMINI_PRICES.card(spend_guard.VENDOR_VERTEX, model) for model in S2_GEMINI_MODELS
    ]
    speech_cards = [
        spend_guard.PriceCard(
            vendor=VENDOR_SARVAM,
            model=model,
            currency="INR",
            per_unit={UNIT_AUDIO_SECONDS: _RUPEES_PER_ASR_SECOND},
            source=_SARVAM_ASR_SOURCE,
        )
        for model in ASR_MODEL_PRICED
    ]
    tts_cards = [
        spend_guard.PriceCard(
            vendor=VENDOR_SARVAM,
            model=TTS_MODEL_SARVAM,
            currency="INR",
            per_unit={UNIT_CHARACTERS: _RUPEES_PER_BULBUL_CHAR},
            source=_SARVAM_TTS_SOURCE,
        ),
        spend_guard.PriceCard(
            vendor=VENDOR_CARTESIA,
            model=TTS_MODEL_CARTESIA,
            currency="USD",
            per_unit={UNIT_CHARACTERS: _USD_PER_CARTESIA_CHAR},
            source=_CARTESIA_SOURCE,
        ),
    ]
    return spend_guard.PriceBook([*gemini_cards, *speech_cards, *tts_cards])


def ledger_path_from_env() -> Path:
    """The shared ledger path. Refuses a missing or relative value (see the module docstring)."""
    raw = os.environ.get("AROHHA_SPEND_LEDGER")
    if not raw:
        raise spend_guard.SpendGuardError(
            "AROHHA_SPEND_LEDGER must be set to the shared ledger's absolute path"
        )
    path = Path(raw)
    if not path.is_absolute():
        raise spend_guard.SpendGuardError("AROHHA_SPEND_LEDGER must be an absolute path")
    return path


def build_guard(
    spike: str = SPIKE_NAME, spike_limit_inr: Decimal = SPIKE_LIMIT_INR
) -> spend_guard.SpendGuard:
    """A guard for this spike, on the shared ledger, inside the Phase 0 total."""
    return spend_guard.SpendGuard(
        spike=spike,
        spike_limit_inr=spike_limit_inr,
        price_book=build_price_book(),
        ledger_path=ledger_path_from_env(),
    )


def billed_seconds(audio_seconds: float) -> int:
    """Sarvam bills per second, rounded up, with a one-second minimum."""
    return max(1, math.ceil(audio_seconds))
