"""The two-tier barge-in machine: duck on voice, restore on backchannel, flush on interruption, by 280 ms."""

from __future__ import annotations

import pytest
from barge_in import (
    KIND_DUCK,
    KIND_INTERRUPT,
    KIND_RESTORE,
    BargeInMachine,
    Classification,
    classify_utterance,
)


@pytest.mark.parametrize(
    "text",
    [
        "hmm",
        "ok",
        "okay",
        "yes",
        "haan",
        "haan haan",
        "ji",
        "achha",
        "avunu",
        "sare",
        "aa",
        "అవును",
        "సరే",
        "హా",
        "ఆ",
        "हां",
        "हाँ",
        "जी",
        "अच्छा",
    ],
)
def test_backchannels(text: str) -> None:
    assert classify_utterance(text) is Classification.BACKCHANNEL


@pytest.mark.parametrize(
    "text",
    [
        "no",
        "wait",
        "stop",
        "ruko",
        "nahi",
        "nahin",
        "kadhu",
        "vaddu",
        "ledu",
        "కాదు",
        "వద్దు",
        "ఆగండి",
        "లేదు",
        "नहीं",
        "रुको",
        "मत",
    ],
)
def test_negation_words_interrupt(text: str) -> None:
    assert classify_utterance(text) is Classification.TRUE_INTERRUPTION


@pytest.mark.parametrize(
    "text",
    ["No, not tomorrow, Friday!", "wait a minute", "actually I need Monday", "తరువాత చూద్దాం", "सुनिए एक मिनट"],
)
def test_two_or_more_words_interrupt(text: str) -> None:
    assert classify_utterance(text) is Classification.TRUE_INTERRUPTION


def test_a_negation_inside_a_backchannel_still_interrupts() -> None:
    assert classify_utterance("haan nahi") is Classification.TRUE_INTERRUPTION


@pytest.mark.parametrize("text", ["monday", "doctor", "క్లినిక్"])
def test_a_single_unknown_word_is_undecided(text: str) -> None:
    assert classify_utterance(text) is Classification.UNDECIDED


def test_empty_or_punctuation_only_is_undecided() -> None:
    assert classify_utterance("") is Classification.UNDECIDED
    assert classify_utterance("...") is Classification.UNDECIDED


def machine_speaking() -> BargeInMachine:
    machine = BargeInMachine()
    machine.bot_started_speaking(0.0)
    assert machine.state == "speaking"
    return machine


def test_voice_while_idle_does_nothing() -> None:
    machine = BargeInMachine()
    assert machine.on_vad_onset(1.0) == []
    assert machine.state == "idle"


def test_voice_while_speaking_ducks_and_keeps_going() -> None:
    machine = machine_speaking()
    actions = machine.on_vad_onset(10.0)
    assert [action.kind for action in actions] == [KIND_DUCK]
    assert machine.state == "ducked"


def test_only_one_duck_per_episode() -> None:
    machine = machine_speaking()
    machine.on_vad_onset(10.0)
    assert machine.on_vad_onset(10.05) == []


def test_backchannel_restores_and_keeps_speaking() -> None:
    machine = machine_speaking()
    machine.on_vad_onset(10.0)
    actions = machine.on_partial_transcript("hmm", 10.2)
    assert [action.kind for action in actions] == [KIND_RESTORE]
    assert machine.state == "speaking"
    record = machine.history[0]
    assert record.decision == "backchannel"
    assert record.decided_at == 10.2


def test_true_interruption_flushes() -> None:
    machine = machine_speaking()
    machine.on_vad_onset(10.0)
    actions = machine.on_partial_transcript("no not tomorrow", 10.2)
    assert [action.kind for action in actions] == [KIND_INTERRUPT]
    assert machine.state == "idle"
    assert machine.history[0].decision == "true_interruption"


def test_negation_flushes_even_when_said_alone() -> None:
    machine = machine_speaking()
    machine.on_vad_onset(10.0)
    assert [a.kind for a in machine.on_partial_transcript("ruko", 10.15)] == [KIND_INTERRUPT]


def test_undecided_partial_waits_for_the_next_one() -> None:
    machine = machine_speaking()
    machine.on_vad_onset(10.0)
    assert machine.on_partial_transcript("monday", 10.1) == []
    assert machine.state == "ducked"
    assert [a.kind for a in machine.on_partial_transcript("monday please", 10.2)] == [KIND_INTERRUPT]


def test_no_decision_by_280_ms_with_voice_active_interrupts() -> None:
    machine = machine_speaking()
    machine.on_vad_onset(10.0)
    assert machine.on_tick(10.27) == []
    actions = machine.on_tick(10.29)
    assert [action.kind for action in actions] == [KIND_INTERRUPT]
    assert "no decision" in actions[0].reason
    assert machine.history[0].decided_at == 10.29


def test_no_decision_by_280_ms_after_voice_ended_restores() -> None:
    machine = machine_speaking()
    machine.on_vad_onset(10.0)
    machine.on_vad_end(10.1)
    actions = machine.on_tick(10.3)
    assert [action.kind for action in actions] == [KIND_RESTORE]
    assert machine.state == "speaking"


def test_tick_does_nothing_when_no_episode_is_open() -> None:
    machine = machine_speaking()
    assert machine.on_tick(99.0) == []


def test_partials_after_a_decision_are_ignored() -> None:
    machine = machine_speaking()
    machine.on_vad_onset(10.0)
    machine.on_partial_transcript("hmm", 10.2)
    assert machine.on_partial_transcript("no stop", 10.25) == []


def test_assistant_finishing_ends_an_open_episode_without_a_flush() -> None:
    machine = machine_speaking()
    machine.on_vad_onset(10.0)
    assert machine.bot_stopped_speaking(10.1) == []
    assert machine.state == "idle"
    assert machine.history[0].decision == "ended"


def test_a_second_episode_can_follow_a_backchannel() -> None:
    machine = machine_speaking()
    machine.on_vad_onset(10.0)
    machine.on_partial_transcript("hmm", 10.2)
    assert [a.kind for a in machine.on_vad_onset(11.0)] == [KIND_DUCK]
    assert len(machine.history) == 1
    assert machine.current is not None
    assert machine.current.onset_at == 11.0


def test_duck_happens_within_the_budget() -> None:
    machine = machine_speaking()
    machine.on_vad_onset(10.0)
    assert machine.current is not None
    assert machine.current.duck_at - machine.current.onset_at <= 0.12
