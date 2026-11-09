"""Transcript truncation (SC-161): the conversation memory must never keep words the caller did not hear."""

from __future__ import annotations

import pytest
from playback_tracker import PlaybackTracker, WordTiming


def words(*pairs: tuple[str, float, float]) -> list[WordTiming]:
    return [WordTiming(word, start, end) for word, start, end in pairs]


def test_clause_level_keeps_only_fully_played_clauses() -> None:
    tracker = PlaybackTracker(downstream_offset_s=0.0)
    tracker.begin_clause("First clause.")
    tracker.audio_handed_off(1.0)
    tracker.begin_clause("Second clause.")
    tracker.audio_handed_off(1.0)
    tracker.finish_clause()
    result = tracker.truncate(queued_s=0.0)
    assert result.committed_text == "First clause. Second clause."
    assert result.method == "clause_level"


def test_a_clause_not_yet_finished_is_treated_as_interrupted() -> None:
    tracker = PlaybackTracker(downstream_offset_s=0.0)
    tracker.begin_clause("Open clause.")
    tracker.audio_handed_off(1.0)
    assert tracker.truncate(queued_s=0.0).committed_text == ""


def test_interrupted_clause_counts_as_unspoken_without_word_timing() -> None:
    tracker = PlaybackTracker(downstream_offset_s=0.0)
    tracker.begin_clause("First clause.")
    tracker.audio_handed_off(1.0)
    tracker.begin_clause("Second clause that was cut off.")
    tracker.audio_handed_off(0.6)
    result = tracker.truncate(queued_s=0.5)
    assert result.committed_text == "First clause."
    assert result.dropped_text == "Second clause that was cut off."


def test_clause_is_not_committed_until_its_audio_has_played_downstream() -> None:
    tracker = PlaybackTracker(downstream_offset_s=0.1)
    tracker.begin_clause("Only clause.")
    tracker.audio_handed_off(1.0)
    tracker.finish_clause()
    # All handed off, but the last 0.15 s is still queued or in flight, so the clause was not fully played.
    result = tracker.truncate(queued_s=0.05)
    assert result.committed_text == ""
    assert result.dropped_text == "Only clause."


def test_played_position_formula() -> None:
    tracker = PlaybackTracker(downstream_offset_s=0.12, drop_margin_s=0.02)
    tracker.begin_clause("x")
    tracker.audio_handed_off(2.0)
    result = tracker.truncate(queued_s=0.5)
    assert result.played_position_s == pytest.approx(2.0 - 0.5 - 0.12 - 0.02)
    assert result.handed_off_s == pytest.approx(2.0)


def test_word_timing_keeps_only_words_that_finished_playing() -> None:
    tracker = PlaybackTracker(downstream_offset_s=0.0)
    tracker.begin_clause(
        "Consultation fee is five hundred",
        word_timings=words(
            ("Consultation", 0.0, 0.5),
            ("fee", 0.5, 0.8),
            ("is", 0.8, 0.9),
            ("five", 0.9, 1.2),
            ("hundred", 1.2, 1.7),
        ),
    )
    tracker.audio_handed_off(1.7)
    result = tracker.truncate(queued_s=0.75)
    assert result.played_position_s == pytest.approx(0.95)
    assert result.committed_text == "Consultation fee is"
    assert result.dropped_text == "five hundred"
    assert result.method == "word_timestamps"


def test_a_word_being_spoken_is_dropped() -> None:
    tracker = PlaybackTracker(downstream_offset_s=0.0)
    tracker.begin_clause("alpha beta", word_timings=words(("alpha", 0.0, 0.5), ("beta", 0.5, 1.0)))
    tracker.audio_handed_off(1.0)
    result = tracker.truncate(queued_s=0.3)  # the played position is 0.7 s, inside "beta"
    assert result.committed_text == "alpha"
    assert result.dropped_text == "beta"


def test_word_timing_positions_are_relative_to_the_clause_start() -> None:
    tracker = PlaybackTracker(downstream_offset_s=0.0)
    tracker.begin_clause("one two", word_timings=words(("one", 0.0, 0.5), ("two", 0.5, 1.0)))
    tracker.audio_handed_off(1.0)
    tracker.begin_clause("three four", word_timings=words(("three", 0.0, 0.5), ("four", 0.5, 1.0)))
    tracker.audio_handed_off(1.0)
    result = tracker.truncate(queued_s=0.4)  # the played position is 1.6 s, inside "four" (1.5 to 2.0)
    assert result.committed_text == "one two three"
    assert result.dropped_text == "four"


def test_nothing_played_commits_nothing() -> None:
    tracker = PlaybackTracker(downstream_offset_s=0.1)
    tracker.begin_clause("alpha", word_timings=words(("alpha", 0.0, 0.5)))
    tracker.audio_handed_off(0.05)
    result = tracker.truncate(queued_s=0.05)
    assert result.played_position_s == 0.0
    assert result.committed_text == ""


def test_with_no_audio_at_all() -> None:
    tracker = PlaybackTracker(downstream_offset_s=0.0)
    result = tracker.truncate(queued_s=0.0)
    assert result.committed_text == ""
    assert result.method == "no_audio"


def test_estimated_position_can_only_drop_more_words_as_the_offset_grows() -> None:
    def committed(offset: float) -> str:
        tracker = PlaybackTracker(downstream_offset_s=offset)
        tracker.begin_clause(
            "a b c d",
            word_timings=words(("a", 0.0, 0.25), ("b", 0.25, 0.5), ("c", 0.5, 0.75), ("d", 0.75, 1.0)),
        )
        tracker.audio_handed_off(1.0)
        return tracker.truncate(queued_s=0.0).committed_text

    results = [committed(offset) for offset in (0.0, 0.1, 0.3, 0.6, 1.1)]
    assert results == ["a b c d", "a b c", "a b", "a", ""]
    assert all(results[i].startswith(results[i + 1]) for i in range(len(results) - 1))


def test_a_clause_with_timings_after_an_earlier_interrupted_clause_is_dropped() -> None:
    tracker = PlaybackTracker(downstream_offset_s=0.0)
    tracker.begin_clause("first clause no timing")
    tracker.audio_handed_off(1.0)
    tracker.begin_clause("second clause", word_timings=words(("second", 0.0, 0.5), ("clause", 0.5, 1.0)))
    tracker.audio_handed_off(0.2)
    result = tracker.truncate(queued_s=0.5)
    assert result.committed_text == ""
    assert "first clause no timing" in result.dropped_text
    assert "second" in result.dropped_text
