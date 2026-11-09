"""The Krisp and Smart Turn mock (P0-V3 Q8, Q9, SC-164)."""

from __future__ import annotations

import array

import pytest
from mocks.chaos import ChaosProfile
from mocks.noise_and_turn import KrispSmartTurnMock

from arohha_contracts.providers import (
    AudioFrame,
    NoiseAndTurnProvider,
    ProviderRejectedError,
    ProviderUnavailableError,
)


def tone(amplitude: int, milliseconds: int = 20, sample_rate: int = 8000) -> AudioFrame:
    count = sample_rate * milliseconds // 1000
    samples = array.array("h", [amplitude if index % 2 else -amplitude for index in range(count)])
    return AudioFrame(pcm_s16le=samples.tobytes(), sample_rate_hz=sample_rate)


def test_mock_conforms_to_the_port() -> None:
    adapter: NoiseAndTurnProvider = KrispSmartTurnMock()
    assert isinstance(adapter, NoiseAndTurnProvider)


async def test_denoise_silences_low_level_noise_and_keeps_speech() -> None:
    mock = KrispSmartTurnMock()
    quiet = tone(50)
    cleaned = await mock.denoise(quiet)
    assert cleaned.pcm_s16le == bytes(len(quiet.pcm_s16le))
    loud = tone(5000)
    assert (await mock.denoise(loud)).pcm_s16le == loud.pcm_s16le


async def test_voice_activity_follows_energy() -> None:
    mock = KrispSmartTurnMock()
    assert (await mock.classify_voice_activity(tone(5000))).is_speech is True
    assert (await mock.classify_voice_activity(tone(10))).is_speech is False


async def test_unsupported_sample_rates_are_refused() -> None:
    mock = KrispSmartTurnMock()
    with pytest.raises(ProviderRejectedError):
        await mock.denoise(tone(1000, sample_rate=11025))


async def test_end_of_turn_uses_trailing_silence_by_default() -> None:
    mock = KrispSmartTurnMock()
    speech_then_silence = [tone(5000), tone(5000), *[tone(0) for _ in range(12)]]
    prediction = await mock.predict_end_of_turn(speech_then_silence, "hi-IN")
    assert prediction.turn_complete is True
    assert prediction.language_supported is True
    still_talking = [tone(0), tone(5000)]
    assert (await mock.predict_end_of_turn(still_talking, "hi-IN")).turn_complete is False


async def test_telugu_is_flagged_as_unsupported_by_the_turn_model() -> None:
    prediction = await KrispSmartTurnMock().predict_end_of_turn([tone(0)] * 12, "te-IN")
    assert prediction.language_supported is False


async def test_scripted_predictions_are_used_in_order() -> None:
    mock = KrispSmartTurnMock()
    mock.queue_prediction(False, 0.2)
    prediction = await mock.predict_end_of_turn([tone(0)] * 12, "en-IN")
    assert prediction.turn_complete is False
    assert prediction.probability == 0.2
    assert (await mock.predict_end_of_turn([tone(0)] * 12, "en-IN")).turn_complete is True


async def test_chaos_failure_is_reported_as_a_provider_error() -> None:
    mock = KrispSmartTurnMock(chaos=ChaosProfile(fail_next=1))
    with pytest.raises(ProviderUnavailableError):
        await mock.denoise(tone(1000))
