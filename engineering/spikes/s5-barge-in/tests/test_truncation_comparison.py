"""E-04's comparison of the kept transcript with the audio the caller received, and the pieces it relies on."""

from __future__ import annotations

import pytest
from experiments import ClauseAudio, compare_committed_to_heard
from gain_stage import DuckingController
from playback_tracker import PlaybackTracker, WordTiming
from rtp_analysis import AudioLevel, audible_span_seconds

ONE_SECOND = bytes(16000)


def timed_clause(text: str, *ends: float) -> ClauseAudio:
    words = text.split()
    timings = tuple(
        WordTiming(word, ends[index - 1] if index else 0.0, end)
        for index, (word, end) in enumerate(zip(words, ends, strict=True))
    )
    return ClauseAudio(text=text, pcm=ONE_SECOND, word_timings=timings)


def truncate(clauses: list[ClauseAudio], handed_off: float, queued: float, offset: float = 0.0):
    tracker = PlaybackTracker(downstream_offset_s=offset)
    position = 0.0
    for clause in clauses:
        tracker.add_planned_clause(
            clause.text,
            start_s=position,
            end_s=position + clause.duration_s,
            word_timings=clause.word_timings,
        )
        position += clause.duration_s
    tracker.set_handed_off_total(handed_off)
    return tracker.truncate(queued)


def test_keeping_exactly_what_was_heard_shows_no_error() -> None:
    clauses = [timed_clause("alpha beta", 0.4, 1.0)]
    result = truncate(clauses, handed_off=0.5, queued=0.0)
    comparison = compare_committed_to_heard(result, clauses, heard_seconds=0.5)
    assert comparison["committed_words"] == 1
    assert comparison["heard_words"] == 1
    assert comparison["overshoot_words"] == 0
    assert comparison["undershoot_words"] == 0
    assert comparison["method"] == "word_timestamps"


def test_a_conservative_estimate_is_undershoot_and_never_overshoot() -> None:
    clauses = [timed_clause("alpha beta gamma", 0.3, 0.6, 1.0)]
    # The caller heard 0.7 s, but the estimate only reached 0.5 s.
    result = truncate(clauses, handed_off=0.5, queued=0.0)
    comparison = compare_committed_to_heard(result, clauses, heard_seconds=0.7)
    assert comparison["committed_words"] == 1
    assert comparison["heard_words"] == 2
    assert comparison["undershoot_words"] == 1
    assert comparison["overshoot_words"] == 0
    assert comparison["undershoot_ms"] == pytest.approx(400.0)
    assert comparison["overshoot_ms"] == 0.0


def test_a_late_estimate_is_flagged_as_overshoot() -> None:
    clauses = [timed_clause("alpha beta gamma", 0.3, 0.6, 1.0)]
    # The estimate reaches 1.0 s, but the caller only heard 0.5 s: this would be a rejection.
    result = truncate(clauses, handed_off=1.0, queued=0.0)
    comparison = compare_committed_to_heard(result, clauses, heard_seconds=0.5)
    assert comparison["committed_words"] == 3
    assert comparison["heard_words"] == 1
    assert comparison["overshoot_words"] == 2
    assert comparison["overshoot_ms"] == pytest.approx(500.0)


def test_clause_level_speech_compares_whole_clauses() -> None:
    clauses = [
        ClauseAudio(text="one two three", pcm=ONE_SECOND),
        ClauseAudio(text="four five", pcm=ONE_SECOND),
    ]
    result = truncate(clauses, handed_off=1.6, queued=0.0)
    comparison = compare_committed_to_heard(result, clauses, heard_seconds=1.2)
    assert comparison["method"] == "clause_level"
    # Only the first clause was fully played, so only its three words are kept and counted as heard.
    assert comparison["committed_words"] == 3
    assert comparison["heard_words"] == 3
    assert comparison["overshoot_words"] == 0


def test_a_later_clause_uses_its_own_offset() -> None:
    clauses = [timed_clause("alpha beta", 0.5, 1.0), timed_clause("gamma delta", 0.5, 1.0)]
    result = truncate(clauses, handed_off=1.6, queued=0.0)
    comparison = compare_committed_to_heard(result, clauses, heard_seconds=1.6)
    assert comparison["committed_words"] == 3
    assert comparison["heard_words"] == 3


def test_nothing_heard_and_nothing_kept() -> None:
    clauses = [timed_clause("alpha", 0.5)]
    result = truncate(clauses, handed_off=0.1, queued=0.1)
    comparison = compare_committed_to_heard(result, clauses, heard_seconds=0.0)
    assert comparison["committed_words"] == 0
    assert comparison["heard_words"] == 0
    assert comparison["overshoot_ms"] == 0.0


def test_audible_span_measures_first_to_last_audible_packet() -> None:
    levels = [
        AudioLevel(10.0, -100.0, 1),  # silence before the speech
        AudioLevel(10.02, -20.0, 2),
        AudioLevel(10.04, -20.0, 3),
        AudioLevel(10.06, -100.0, 4),  # silence after the flush
    ]
    assert audible_span_seconds(levels) == pytest.approx(0.04)


def test_audible_span_of_silence_is_zero() -> None:
    assert audible_span_seconds([AudioLevel(1.0, -100.0, 1)]) == 0.0


def test_controller_counts_speech_but_not_silence() -> None:
    controller = DuckingController(8000)
    controller.process(bytes(320))
    assert controller.speech_bytes_processed == 0
    speech = b"\x10\x00" * 160
    controller.process(speech)
    assert controller.speech_bytes_processed == 320
