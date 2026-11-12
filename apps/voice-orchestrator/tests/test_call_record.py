"""The parts of the call row and the recording that need no database and no vendor."""

from __future__ import annotations

import wave
from array import array
from pathlib import Path

import pytest
from call_log import mask_numbers, percentile
from call_recorder import RECORDING_SAMPLE_RATE, CallRecorder
from call_session import VOICES, EngineOptions


def test_long_digit_runs_are_masked_and_prices_are_kept() -> None:
    assert mask_numbers("my number is 98480 12345 ok") == "my number is [number] ok"
    assert mask_numbers("card 4111-1111-1111-1111") == "card [number]"
    assert mask_numbers("is it 6 rupees or 300 paise") == "is it 6 rupees or 300 paise"


def test_percentile_is_nearest_rank() -> None:
    assert percentile([], 0.5) is None
    assert percentile([900], 0.95) == 900
    assert percentile([1000, 3000, 2000, 4000], 0.5) == 2000
    assert percentile([1000, 3000, 2000, 4000], 0.95) == 4000


def test_recording_has_caller_left_and_agent_right(tmp_path: Path) -> None:
    recorder = CallRecorder(RECORDING_SAMPLE_RATE)
    recorder.caller(b"\x01\x00" * 160)  # before the start: ignored
    recorder.start()
    recorder.caller(array("h", [100] * 320).tobytes())
    recorder.agent(array("h", [-200] * 160).tobytes())
    path = tmp_path / "tenant" / "call.wav"
    recorder.write(path)

    with wave.open(str(path), "rb") as file:
        assert (file.getnchannels(), file.getsampwidth(), file.getframerate()) == (
            2,
            2,
            RECORDING_SAMPLE_RATE,
        )
        samples = array("h", file.readframes(file.getnframes()))
    left, right = samples[0::2], samples[1::2]
    assert len(left) == len(right)
    assert list(left[:320]) == [100] * 320
    assert [value for value in right if value] == [-200] * 160
    assert not path.with_suffix(".part").exists()


def test_agent_audio_at_another_rate_is_resampled(tmp_path: Path) -> None:
    recorder = CallRecorder(24000)
    recorder.start()
    recorder.agent(array("h", [1000] * 24000).tobytes())
    recorder.write(tmp_path / "call.wav")
    with wave.open(str(tmp_path / "call.wav"), "rb") as file:
        # One second at 24 kHz is one second at 16 kHz, give or take the resampler's edges.
        assert abs(file.getnframes() - RECORDING_SAMPLE_RATE) < 800


def test_engine_defaults_are_the_phone_call_settings() -> None:
    engine = EngineOptions(llm_model="gemini-3.5-flash")
    assert engine.as_json()["asr_language"] == "auto"
    assert engine.as_json()["voices"] == VOICES


@pytest.mark.parametrize(
    "change",
    [
        {"llm_model": "gemini-2.5-flash"},
        {"asr_model": "whisper"},
        {"asr_language": "ta-IN"},
        {"silence_ms": 50},
        {"voices": {"te-IN": "kavitha_te_conversation"}},
        {"voices": {**VOICES, "en-IN": " "}},
    ],
)
def test_engine_refuses_what_a_call_cannot_use(change: dict[str, object]) -> None:
    settings: dict[str, object] = {"llm_model": "gemini-3.5-flash", **change}
    with pytest.raises(ValueError, match=r"must be|is needed"):
        EngineOptions(**settings)  # type: ignore[arg-type]
