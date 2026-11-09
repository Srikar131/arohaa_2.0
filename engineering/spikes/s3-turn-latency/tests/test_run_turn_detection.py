"""E-06's two detector paths: Smart Turn asked at every stop, and Silero alone on the sample clock."""

from __future__ import annotations

import asyncio
import io
import math
import struct
import wave

import pytest
from caller_clips import CallerClip, clip_from_wav
from fakes import VirtualClock
from realtime_clock import FramePacer
from run_turn_detection import (
    CaseResult,
    VadOnlyResult,
    run_case,
    run_vad_only_case,
    summarize,
    summarize_vad_only,
)
from s3_config import LANGUAGE_MODES
from turn_cases import EXPECT_COMPLETE, EXPECT_INCOMPLETE, TurnCase
from turn_detection import DetectorEvent, TurnVerdict

TE = LANGUAGE_MODES["te-IN"]


def tone_wav(seconds: float = 0.6) -> bytes:
    rate = 8000
    frames = b"".join(
        struct.pack("<h", int(12000 * math.sin(2 * math.pi * 800 * n / rate)))
        for n in range(int(seconds * rate))
    )
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(frames)
    return buffer.getvalue()


def make_clip() -> CallerClip:
    return clip_from_wav("clip-1", "synthetic", "voice", "te-IN", tone_wav())


def make_case(expected: str = EXPECT_COMPLETE) -> TurnCase:
    return TurnCase("te-IN-complete-0", TE, "రూట్ కెనాల్ ధర ఎంత?", expected)


class ScriptedDetector:
    """Emits scripted events at given frame numbers and scripted verdicts."""

    name = "fake"
    measures_turn_detection = True

    def __init__(
        self,
        clock: VirtualClock,
        events: dict[int, DetectorEvent],
        verdicts: list[TurnVerdict] | None = None,
    ) -> None:
        self.clock = clock
        self.events = events
        self.verdicts = list(verdicts or [])
        self.frames = 0
        self.evaluations = 0
        self.last_probability = 0.3

    def begin_turn(self, voice_end_sample: int) -> None:
        self.frames = 0

    async def on_frame(self, frame: bytes) -> list[DetectorEvent]:
        self.frames += 1
        event = self.events.get(self.frames)
        return [event] if event is not None else []

    async def evaluate_turn(self) -> TurnVerdict:
        self.clock.advance(0.06)
        self.evaluations += 1
        return self.verdicts.pop(0)

    def describe(self) -> dict:
        return {"name": self.name}

    async def close(self) -> None: ...


def virtual_pacer(clock: VirtualClock):
    def make() -> FramePacer:
        async def wait_until(deadline: float) -> None:
            clock.now = max(clock.now, deadline)

        return FramePacer(wait_until=wait_until, clock=clock)

    return make


def run(detector: ScriptedDetector, clock: VirtualClock, clip: CallerClip, case: TurnCase) -> CaseResult:
    return asyncio.run(run_case(detector, case, clip, 0.2, pacer_factory=virtual_pacer(clock), clock=clock))


def test_smart_turn_is_asked_at_every_vad_stop() -> None:
    clock = VirtualClock()
    clip = make_clip()
    detector = ScriptedDetector(
        clock,
        {10: DetectorEvent.VAD_STOPPED, 40: DetectorEvent.VAD_STOPPED},
        [TurnVerdict.INCOMPLETE, TurnVerdict.COMPLETE],
    )
    result = run(detector, clock, clip, make_case())
    assert detector.evaluations == 2
    assert result.vad_stop_count == 2
    assert result.predicted == EXPECT_COMPLETE
    assert result.fallback_timeout is False
    assert result.smart_turn_probability == pytest.approx(0.3)


def test_an_unfinished_turn_that_only_the_fallback_ends_stays_incomplete() -> None:
    clock = VirtualClock()
    detector = ScriptedDetector(
        clock,
        {10: DetectorEvent.VAD_STOPPED, 60: DetectorEvent.TURN_FALLBACK_COMPLETE},
        [TurnVerdict.INCOMPLETE],
    )
    result = run(detector, clock, make_clip(), make_case(EXPECT_INCOMPLETE))
    assert result.predicted == "incomplete"
    assert result.fallback_timeout is True
    assert result.correct
    assert result.t_vad_ms is None


def test_a_turn_ended_before_the_voice_ended_is_an_early_cut() -> None:
    clock = VirtualClock()
    clip = make_clip()
    assert clip.voice_end_sample > 800
    detector = ScriptedDetector(clock, {5: DetectorEvent.VAD_STOPPED}, [TurnVerdict.COMPLETE])
    result = run(detector, clock, clip, make_case())
    assert result.early_cut is True
    assert result.t_vad_ms is not None
    assert result.t_vad_ms < 0


def test_a_normal_finish_is_not_an_early_cut() -> None:
    clock = VirtualClock()
    clip = make_clip()
    frames_past_end = clip.voice_end_sample // 160 + 12
    detector = ScriptedDetector(clock, {frames_past_end: DetectorEvent.VAD_STOPPED}, [TurnVerdict.COMPLETE])
    result = run(detector, clock, clip, make_case())
    assert result.early_cut is False
    assert result.t_vad_ms is not None
    assert result.t_vad_ms > 200


def test_an_unfinished_sentence_called_complete_is_a_false_endpoint() -> None:
    clock = VirtualClock()
    clip = make_clip()
    frames_past_end = clip.voice_end_sample // 160 + 12
    detector = ScriptedDetector(clock, {frames_past_end: DetectorEvent.VAD_STOPPED}, [TurnVerdict.COMPLETE])
    result = run(detector, clock, clip, make_case(EXPECT_INCOMPLETE))
    assert result.false_endpoint is True
    assert result.early_cut is False


def test_summary_counts_early_cuts_and_false_endpoints() -> None:
    rows = [
        CaseResult(
            "a", "te-IN", EXPECT_COMPLETE, 0.2, True, EXPECT_COMPLETE, -300.0, 60.0, False, 1, True, 0.9
        ),
        CaseResult(
            "b", "te-IN", EXPECT_COMPLETE, 0.2, True, EXPECT_COMPLETE, 320.0, 60.0, False, 1, False, 0.8
        ),
        CaseResult(
            "c", "te-IN", EXPECT_INCOMPLETE, 0.2, True, EXPECT_COMPLETE, 320.0, 60.0, False, 1, False, 0.7
        ),
        CaseResult("d", "te-IN", EXPECT_INCOMPLETE, 0.2, True, "incomplete", None, 60.0, True, 1, False, 0.2),
    ]
    summary = summarize(rows)["0.2"]
    te = summary["by_language"]["te-IN"]
    assert te["early_cut"] == 1
    assert te["false_endpoints"] == 1
    assert te["incomplete_held"] == 1
    assert te["accuracy"] == pytest.approx(0.75)
    # An early cut is not a clean finish, so it stays out of the timing.
    assert summary["t_vad_ms_finished_turns"]["n"] == 1
    assert summary["t_vad_ms_finished_turns"]["p50_ms"] == pytest.approx(320.0)


def test_silero_alone_ends_the_turn_at_the_first_stop_after_the_voice() -> None:
    clock = VirtualClock()
    clip = make_clip()
    frames_past_end = clip.voice_end_sample // 160 + 20
    detector = ScriptedDetector(clock, {frames_past_end: DetectorEvent.VAD_STOPPED})
    result = asyncio.run(run_vad_only_case(detector, make_case(), clip, 0.4))
    assert result.vad_stopped is True
    assert result.early_cut is False
    expected = frames_past_end * 20.0 - clip.voice_end_sample / 8000 * 1000
    assert result.t_vad_ms == pytest.approx(expected, abs=0.01)
    assert detector.evaluations == 0


def test_silero_alone_counts_a_stop_inside_the_sentence_as_an_early_cut() -> None:
    clock = VirtualClock()
    detector = ScriptedDetector(clock, {5: DetectorEvent.VAD_STOPPED})
    result = asyncio.run(run_vad_only_case(detector, make_case(), make_clip(), 0.3))
    assert result.early_cut is True
    assert result.t_vad_ms is not None
    assert result.t_vad_ms < 0


def test_silero_alone_never_calls_an_unfinished_clip_an_early_cut() -> None:
    clock = VirtualClock()
    detector = ScriptedDetector(clock, {5: DetectorEvent.VAD_STOPPED})
    result = asyncio.run(run_vad_only_case(detector, make_case(EXPECT_INCOMPLETE), make_clip(), 0.3))
    assert result.vad_stopped is True
    assert result.early_cut is False


def test_silero_alone_reports_a_clip_with_no_stop() -> None:
    clock = VirtualClock()
    detector = ScriptedDetector(clock, {})
    result = asyncio.run(run_vad_only_case(detector, make_case(), make_clip(), 0.5))
    assert result.vad_stopped is False
    assert result.t_vad_ms is None


def test_vad_only_summary_gives_both_rates_and_clean_timing() -> None:
    rows = [
        VadOnlyResult("a", "te-IN", EXPECT_COMPLETE, 0.3, True, 360.0, False),
        VadOnlyResult("b", "te-IN", EXPECT_COMPLETE, 0.3, True, -500.0, True),
        VadOnlyResult("c", "te-IN", EXPECT_INCOMPLETE, 0.3, True, 355.0, False),
        VadOnlyResult("d", "te-IN", EXPECT_INCOMPLETE, 0.3, False, None, False),
    ]
    summary = summarize_vad_only(rows)["0.3"]
    te = summary["by_language"]["te-IN"]
    assert te["finished_total"] == 2
    assert te["early_cut"] == 1
    assert te["unfinished_total"] == 2
    assert te["false_endpoints"] == 1
    assert te["vad_missed"] == 1
    assert te["t_vad_ms_finished_not_cut"]["n"] == 1
    assert summary["t_vad_ms_finished_not_cut"]["p50_ms"] == pytest.approx(360.0)
