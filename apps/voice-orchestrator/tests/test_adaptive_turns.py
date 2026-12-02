"""The silence that ends the caller's turn can follow what they are saying, when a plan asks for it."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from call_session import CallSession
from pipeline.turn_detector import EXTENDED_SILENCE_MS, MIN_SILENCE_MS, IndicTurnDetector
from tenant_facts import engine_options_from_profile

from arohha_contracts.providers import AsrConfigUpdate, ProviderUnavailableError


class _Asr:
    def __init__(self, *, refuse: bool = False) -> None:
        self.updates: list[AsrConfigUpdate] = []
        self._refuse = refuse

    async def update_config(self, update: AsrConfigUpdate) -> None:
        if self._refuse:
            raise ProviderUnavailableError("the session did not take the change")
        self.updates.append(update)


def _call(*, adaptive: bool) -> Any:
    return SimpleNamespace(_adaptive_turns=adaptive, _asr_silence_ms=500, _log=lambda *_a, **_k: None)


def _set(call: Any, asr: _Asr, silence_ms: int) -> None:
    asyncio.run(CallSession._set_silence_window(call, asr, silence_ms))  # type: ignore[arg-type]


def test_the_window_shortens_after_a_finished_question_and_lengthens_mid_thought() -> None:
    detector = IndicTurnDetector(500)
    call, asr = _call(adaptive=True), _Asr()

    _set(call, asr, detector.on_partial("consultation price entha", 0.0))
    _set(call, asr, detector.on_partial("consultation price entha", 0.1))  # unchanged: nothing sent
    _set(call, asr, detector.on_partial("appointment kavali kani", 0.2))

    assert [update.silence_duration_ms for update in asr.updates] == [MIN_SILENCE_MS, EXTENDED_SILENCE_MS]
    assert call._asr_silence_ms == EXTENDED_SILENCE_MS


def test_a_plan_that_has_not_asked_for_it_keeps_the_fixed_window() -> None:
    call, asr = _call(adaptive=False), _Asr()

    _set(call, asr, MIN_SILENCE_MS)

    assert asr.updates == []
    assert call._asr_silence_ms == 500


def test_one_refusal_from_the_vendor_stops_further_changes_on_that_call() -> None:
    call, asr = _call(adaptive=True), _Asr(refuse=True)

    _set(call, asr, MIN_SILENCE_MS)

    assert call._adaptive_turns is False
    assert call._asr_silence_ms == 500


def test_the_plan_voice_profile_switches_it_on() -> None:
    model = "gemini-3.5-flash"
    assert (
        engine_options_from_profile({"adaptive_turns": True}, default_llm_model=model).adaptive_turns is True
    )
    assert engine_options_from_profile({}, default_llm_model=model).adaptive_turns is False
