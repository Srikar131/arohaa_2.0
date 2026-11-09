"""The ducking gain: reaches -12 dB smoothly, restores to unity, never clicks and never distorts."""

from __future__ import annotations

import itertools
import math
import struct

import pytest
from gain_stage import DEFAULT_RAMP_MS, DuckingController, SmoothedGain, db_to_linear

RATE = 8000
MINUS_12_DB = 10 ** (-12 / 20)


def samples_of(pcm: bytes) -> list[int]:
    return list(struct.unpack(f"<{len(pcm) // 2}h", pcm))


def constant_pcm(value: int, count: int) -> bytes:
    return struct.pack(f"<{count}h", *([value] * count))


def test_db_to_linear_reference_points() -> None:
    assert db_to_linear(0.0) == 1.0
    assert db_to_linear(-20.0) == pytest.approx(0.1)
    assert db_to_linear(-12.0) == pytest.approx(0.2511886, abs=1e-6)


def test_unity_gain_passes_audio_through_untouched() -> None:
    pcm = constant_pcm(1234, 100)
    assert SmoothedGain(RATE).apply(pcm) == pcm


def test_duck_reaches_minus_12_db_after_the_ramp() -> None:
    gain = SmoothedGain(RATE, ramp_ms=10.0)
    gain.set_target_db(-12.0)
    # The ramp is 80 samples at 8 kHz. Run well past it.
    samples = samples_of(gain.apply(constant_pcm(10000, 200)))
    assert samples[-1] == round(10000 * MINUS_12_DB)
    assert gain.current == pytest.approx(MINUS_12_DB)


def test_ramp_is_smooth_with_no_step_larger_than_the_slope() -> None:
    gain = SmoothedGain(RATE, ramp_ms=10.0)
    gain.set_target_db(-12.0)
    samples = samples_of(gain.apply(constant_pcm(10000, 100)))
    steps = [abs(b - a) for a, b in itertools.pairwise(samples)]
    # A linear ramp from 10000 down to about 2512 over 80 samples moves about 94 per sample.
    assert max(steps) < 100
    assert samples[0] > samples[50] > samples[-1] - 1


def test_ramp_length_follows_the_setting() -> None:
    assert pytest.approx(10.0) == DEFAULT_RAMP_MS
    slow = SmoothedGain(RATE, ramp_ms=20.0)
    slow.set_target_db(-12.0)
    slow.apply(constant_pcm(1000, 80))  # half way through a 160-sample ramp
    assert MINUS_12_DB < slow.current < 1.0


def test_restore_returns_to_exactly_unity() -> None:
    gain = SmoothedGain(RATE, ramp_ms=10.0)
    gain.set_target_db(-12.0)
    gain.apply(constant_pcm(10000, 200))
    gain.set_target_db(0.0)
    samples = samples_of(gain.apply(constant_pcm(10000, 200)))
    assert samples[-1] == 10000
    assert gain.current == pytest.approx(1.0)


def test_loud_audio_is_clipped_not_wrapped() -> None:
    gain = SmoothedGain(RATE, ramp_ms=1.0, initial_db=6.0)
    gain.set_target_db(6.0)
    samples = samples_of(gain.apply(constant_pcm(30000, 10)))
    assert max(samples) == 32767
    negative = samples_of(gain.apply(constant_pcm(-30000, 10)))
    assert min(negative) == -32768


def test_repeated_commands_do_not_restart_the_ramp() -> None:
    gain = SmoothedGain(RATE, ramp_ms=10.0)
    gain.set_target_db(-12.0)
    gain.apply(constant_pcm(1000, 40))
    midway = gain.current
    gain.set_target_db(-12.0)
    gain.apply(constant_pcm(1000, 1))
    assert gain.current <= midway


def test_gain_carries_across_chunks() -> None:
    gain = SmoothedGain(RATE, ramp_ms=10.0)
    gain.set_target_db(-12.0)
    first = samples_of(gain.apply(constant_pcm(8000, 40)))
    second = samples_of(gain.apply(constant_pcm(8000, 40)))
    assert second[0] < first[-1]
    assert math.isclose(gain.current, MINUS_12_DB, rel_tol=0.02)


def test_controller_commands_are_counted_and_applied() -> None:
    controller = DuckingController(RATE)
    assert not controller.ducked
    controller.duck()
    assert controller.ducked
    controller.process(constant_pcm(1000, 400))
    assert controller.gain_linear == pytest.approx(MINUS_12_DB)
    controller.restore()
    assert not controller.ducked
    controller.process(constant_pcm(1000, 400))
    assert controller.gain_linear == pytest.approx(1.0)
    assert (controller.duck_commands, controller.restore_commands) == (1, 1)


def test_controller_adopts_the_output_sample_rate() -> None:
    controller = DuckingController(8000, ramp_ms=10.0)
    controller.set_sample_rate(16000)
    controller.duck()
    # 10 ms at 16 kHz is 160 samples, so at 80 samples the gain is about half way down.
    controller.process(constant_pcm(1000, 80))
    assert MINUS_12_DB < controller.gain_linear < 0.8
