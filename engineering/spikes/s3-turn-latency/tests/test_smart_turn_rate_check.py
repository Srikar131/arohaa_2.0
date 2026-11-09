"""The 8 kHz against 16 kHz check: frame splitting, the verdict at every VAD stop, and the per-language summary."""

from __future__ import annotations

import asyncio

import pytest
from s3_config import LANGUAGE_MODES
from smart_turn_rate_check import (
    NARROW_RATE,
    WIDE_RATE,
    CaseComparison,
    Verdict,
    judge,
    render,
    select_cases,
    split_pcm,
    summarize,
    wide_clip_path,
)
from turn_cases import EXPECT_COMPLETE, EXPECT_INCOMPLETE, TurnCase
from turn_detection import DetectorEvent, TurnVerdict


class Scripted:
    name = "fake"
    measures_turn_detection = True

    def __init__(self, events: dict[int, DetectorEvent], verdicts: list[TurnVerdict]) -> None:
        self.events = events
        self.verdicts = list(verdicts)
        self.frames = 0
        self.evaluations = 0
        self.last_probability = 0.0

    def begin_turn(self, voice_end_sample: int) -> None:
        self.frames = 0

    async def on_frame(self, frame: bytes) -> list[DetectorEvent]:
        self.frames += 1
        event = self.events.get(self.frames)
        return [event] if event is not None else []

    async def evaluate_turn(self) -> TurnVerdict:
        self.evaluations += 1
        self.last_probability = 0.1 * self.evaluations
        return self.verdicts.pop(0)

    def describe(self) -> dict:
        return {}

    async def close(self) -> None: ...


def test_split_pcm_makes_20_ms_frames_at_each_rate() -> None:
    assert [len(frame) for frame in split_pcm(bytes(800), NARROW_RATE)] == [320, 320, 320]
    assert [len(frame) for frame in split_pcm(bytes(1280), WIDE_RATE)] == [640, 640]


def test_split_pcm_pads_the_last_frame() -> None:
    frames = split_pcm(b"\x01\x01" * 170, NARROW_RATE)
    assert len(frames) == 2
    assert frames[1][20:] == bytes(300)


def test_judge_asks_at_every_stop_until_complete() -> None:
    detector = Scripted(
        {3: DetectorEvent.VAD_STOPPED, 6: DetectorEvent.VAD_STOPPED},
        [TurnVerdict.INCOMPLETE, TurnVerdict.COMPLETE],
    )
    verdict = asyncio.run(judge(detector, [bytes(320)] * 10, NARROW_RATE))
    assert verdict == Verdict(True, pytest.approx(0.2), 2)
    assert detector.evaluations == 2


def test_judge_keeps_the_last_probability_when_never_complete() -> None:
    detector = Scripted({3: DetectorEvent.VAD_STOPPED}, [TurnVerdict.INCOMPLETE])
    verdict = asyncio.run(judge(detector, [bytes(320)] * 5, NARROW_RATE))
    assert verdict == Verdict(False, pytest.approx(0.1), 1)


def test_judge_covers_the_trailing_silence() -> None:
    # A stop 20 frames past the 10 frames of audio only happens because silence follows the clip.
    detector = Scripted({30: DetectorEvent.VAD_STOPPED}, [TurnVerdict.COMPLETE])
    assert asyncio.run(judge(detector, [bytes(320)] * 10, NARROW_RATE)).complete


def test_a_clip_with_no_stop_is_not_complete() -> None:
    verdict = asyncio.run(judge(Scripted({}, []), [bytes(320)] * 5, NARROW_RATE))
    assert verdict == Verdict(False, None, 0)


def comparison(language: str, expected: str, narrow: bool, wide: bool) -> CaseComparison:
    return CaseComparison(
        case_id="c",
        language_mode=language,
        expected=expected,
        narrow=Verdict(narrow, 0.3, 1),
        wide=Verdict(wide, 0.7, 1),
    )


def test_summary_counts_each_rate_per_language_and_overall() -> None:
    rows = [
        comparison("te-IN", EXPECT_COMPLETE, False, True),
        comparison("te-IN", EXPECT_COMPLETE, True, True),
        comparison("te-IN", EXPECT_INCOMPLETE, False, False),
        comparison("en-IN", EXPECT_COMPLETE, True, True),
    ]
    summary = summarize(rows)
    te = summary["te-IN"]
    assert te["finished_total"] == 2
    assert te["finished_called_complete_8k"] == 1
    assert te["finished_called_complete_16k"] == 2
    assert te["unfinished_held_8k"] == 1
    assert te["unfinished_held_16k"] == 1
    assert te["same_verdict_at_both_rates"] == 2
    assert te["median_probability_finished_8k"] == pytest.approx(0.3)
    assert te["median_probability_finished_16k"] == pytest.approx(0.7)
    assert summary["all"]["finished_total"] == 3
    assert summary["all"]["finished_called_complete_16k"] == 3


def test_render_has_a_row_per_language() -> None:
    table = render(summarize([comparison("te-IN", EXPECT_COMPLETE, False, True)]))
    assert "| te-IN | 0/1 | 1/1 | 0/0 | 0/0 | 0/1 | 0.3 | 0.7 |" in table
    assert "| all |" in table


def test_select_cases_can_narrow_by_language_and_finished_sentences() -> None:
    te = LANGUAGE_MODES["te-IN"]
    hi = LANGUAGE_MODES["hi-IN"]
    cases = [
        TurnCase("a", te, "one", EXPECT_COMPLETE),
        TurnCase("b", te, "two", EXPECT_INCOMPLETE),
        TurnCase("c", hi, "three", EXPECT_COMPLETE),
    ]
    assert [c.case_id for c in select_cases(cases, None, finished_only=False)] == ["a", "b", "c"]
    assert [c.case_id for c in select_cases(cases, ["te-IN"], finished_only=False)] == ["a", "b"]
    assert [c.case_id for c in select_cases(cases, ["te-IN"], finished_only=True)] == ["a"]
    assert [c.case_id for c in select_cases(cases, None, finished_only=True)] == ["a", "c"]


def test_wide_clip_names_differ_by_text_and_voice() -> None:
    te = LANGUAGE_MODES["te-IN"]
    hi = LANGUAGE_MODES["hi-IN"]
    first = wide_clip_path(TurnCase("a", te, "text one", EXPECT_COMPLETE))
    second = wide_clip_path(TurnCase("b", te, "text two", EXPECT_COMPLETE))
    third = wide_clip_path(TurnCase("c", hi, "text one", EXPECT_COMPLETE))
    assert len({first.name, second.name, third.name}) == 3
