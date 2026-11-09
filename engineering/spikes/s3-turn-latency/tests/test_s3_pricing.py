"""Prices, the guard wiring, and the rule that this spike only writes to the shared ledger."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from s2_config import MODELS as S2_MODELS
from s3_config import TTS_MODEL_CARTESIA, TTS_MODEL_SARVAM, spend_guard
from s3_pricing import (
    ASR_MODEL_PRICED,
    UNIT_AUDIO_SECONDS,
    UNIT_CHARACTERS,
    VENDOR_CARTESIA,
    VENDOR_SARVAM,
    billed_seconds,
    build_guard,
    build_price_book,
    ledger_path_from_env,
)


def test_asr_price_is_paise_accurate() -> None:
    card = build_price_book().card(VENDOR_SARVAM, "saaras:v3-realtime")
    assert card.cost_inr({UNIT_AUDIO_SECONDS: 60}) == Decimal("0.490000")


def test_bulbul_price_uses_the_standard_rate() -> None:
    card = build_price_book().card(VENDOR_SARVAM, TTS_MODEL_SARVAM)
    assert card.cost_inr({UNIT_CHARACTERS: 1000}) == Decimal("2.000000")


def test_cartesia_price_is_converted_from_usd_at_the_guard_rate() -> None:
    card = build_price_book().card(VENDOR_CARTESIA, TTS_MODEL_CARTESIA)
    expected = (Decimal("65") * spend_guard.USD_TO_INR).quantize(spend_guard.INR_QUANTUM)
    assert card.cost_inr({UNIT_CHARACTERS: 1_000_000}) == expected


@pytest.mark.parametrize("model", ASR_MODEL_PRICED)
def test_every_asr_model_has_a_price(model: str) -> None:
    assert build_price_book().card(VENDOR_SARVAM, model).cost_inr({UNIT_AUDIO_SECONDS: 1}) > 0


@pytest.mark.parametrize("model", S2_MODELS)
def test_every_gemini_model_has_a_price(model: str) -> None:
    card = build_price_book().card(spend_guard.VENDOR_VERTEX, model)
    assert card.cost_inr({spend_guard.UNIT_OUTPUT_TOKENS: 1000}) > 0


@pytest.mark.parametrize(("seconds", "billed"), [(0.0, 1), (0.2, 1), (1.0, 1), (1.01, 2), (2.0, 2), (2.5, 3)])
def test_billing_rounds_up_to_whole_seconds_with_a_one_second_minimum(seconds: float, billed: int) -> None:
    assert billed_seconds(seconds) == billed


def test_guard_refuses_a_missing_ledger_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AROHHA_SPEND_LEDGER", raising=False)
    with pytest.raises(spend_guard.SpendGuardError):
        build_guard()


def test_guard_refuses_a_relative_ledger_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AROHHA_SPEND_LEDGER", "relative/ledger.csv")
    with pytest.raises(spend_guard.SpendGuardError):
        ledger_path_from_env()


def test_guard_uses_the_shared_ledger_and_the_s3_limit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ledger = tmp_path / "ledger.csv"
    monkeypatch.setenv("AROHHA_SPEND_LEDGER", str(ledger))
    guard = build_guard()
    with guard.paid_call(VENDOR_SARVAM, "saaras:v4", {UNIT_AUDIO_SECONDS: 2}, note="unit test") as call:
        call.actual({UNIT_AUDIO_SECONDS: 2})
    assert guard.spike == "S3"
    assert guard.spike_limit_inr == Decimal("800")
    assert ledger.is_file()
    assert guard.totals().spike_total_inr == Decimal("0.016334")


def test_an_over_budget_call_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AROHHA_SPEND_LEDGER", str(tmp_path / "ledger.csv"))
    guard = build_guard()
    with pytest.raises(spend_guard.SpendLimitExceeded):
        guard.reserve(VENDOR_SARVAM, TTS_MODEL_SARVAM, {UNIT_CHARACTERS: 500_000})
