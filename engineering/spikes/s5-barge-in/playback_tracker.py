"""Truncating the assistant's transcript to what the caller actually heard (Doc 02:108, SC-161).

Neither LiveKit nor Pipecat exposes a playout position (P0-V3 Q4), so the played position is an estimate:

    played = audio handed to the transport - audio still queued locally - measured downstream delay

The rule from SC-161 is that the estimate must err toward dropping words, because the conversation memory must
not keep words the caller never heard (a rejection trigger for this role):

    * With word timestamps (Cartesia), a word is kept only if its end has passed the played position.
    * Without word timing (Sarvam Bulbul), only clauses whose audio has been fully played are kept. The
      clause that was interrupted counts as unspoken, however far it had got.

Positions are in seconds of assistant audio since the turn's speech started. The tracker is plain logic and is
fed by the pipeline, or by unit tests.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

#: Extra margin subtracted from the played position, so a boundary word is never counted heard by rounding.
DEFAULT_DROP_MARGIN_S: Final = 0.0


@dataclass(frozen=True)
class WordTiming:
    """One word's position inside its clause, in seconds from the clause's first audio sample."""

    word: str
    start_s: float
    end_s: float


@dataclass
class _Clause:
    text: str
    start_s: float
    word_timings: tuple[WordTiming, ...] | None
    end_s: float | None = None


@dataclass(frozen=True)
class TruncationResult:
    """The text the conversation memory keeps, and what the estimate was based on."""

    committed_text: str
    dropped_text: str
    played_position_s: float
    handed_off_s: float
    queued_s: float
    downstream_offset_s: float
    method: str
    clauses: list[str] = field(default_factory=list)


class PlaybackTracker:
    """Tracks each clause's place in the assistant's audio timeline."""

    def __init__(self, *, downstream_offset_s: float, drop_margin_s: float = DEFAULT_DROP_MARGIN_S) -> None:
        self._downstream_offset_s = downstream_offset_s
        self._drop_margin_s = drop_margin_s
        self._handed_off_s = 0.0
        self._clauses: list[_Clause] = []

    def begin_clause(self, text: str, word_timings: Sequence[WordTiming] | None = None) -> None:
        """A clause's audio is about to be handed to the transport. Word timings are relative to its first
        sample."""
        self._finish_open_clause()
        self._clauses.append(
            _Clause(
                text=text,
                start_s=self._handed_off_s,
                word_timings=tuple(word_timings) if word_timings is not None else None,
            )
        )

    def add_planned_clause(
        self,
        text: str,
        *,
        start_s: float,
        end_s: float,
        word_timings: Sequence[WordTiming] | None = None,
    ) -> None:
        """Register a clause whose place in the audio is known, because it was all synthesized first."""
        self._clauses.append(
            _Clause(
                text=text,
                start_s=start_s,
                word_timings=tuple(word_timings) if word_timings is not None else None,
                end_s=end_s,
            )
        )

    def set_handed_off_total(self, seconds: float) -> None:
        """Use a measured total of audio written to the transport, instead of the running count."""
        self._handed_off_s = seconds

    def audio_handed_off(self, seconds: float) -> None:
        """Audio was just written to the transport (this does not mean it was heard yet)."""
        self._handed_off_s += seconds

    def finish_clause(self) -> None:
        """The current clause's audio has all been handed off."""
        self._finish_open_clause()

    def _finish_open_clause(self) -> None:
        if self._clauses and self._clauses[-1].end_s is None:
            self._clauses[-1].end_s = self._handed_off_s

    @property
    def handed_off_s(self) -> float:
        return self._handed_off_s

    def truncate(self, queued_s: float) -> TruncationResult:
        """Estimate the played position after an interruption and return the text to keep and to drop."""
        played = max(0.0, self._handed_off_s - queued_s - self._downstream_offset_s - self._drop_margin_s)
        committed: list[str] = []
        dropped: list[str] = []
        kept_clauses: list[str] = []
        method = "no_audio"
        for clause in self._clauses:
            if clause.word_timings is not None:
                method = "word_timestamps"
                kept, lost = self._words_played(clause, played)
                if kept:
                    committed.append(" ".join(kept))
                    kept_clauses.append(" ".join(kept))
                if lost:
                    dropped.append(" ".join(lost))
            else:
                method = "clause_level" if method != "word_timestamps" else method
                if clause.end_s is not None and clause.end_s <= played:
                    committed.append(clause.text)
                    kept_clauses.append(clause.text)
                else:
                    dropped.append(clause.text)
        return TruncationResult(
            committed_text=" ".join(committed),
            dropped_text=" ".join(dropped),
            played_position_s=round(played, 6),
            handed_off_s=round(self._handed_off_s, 6),
            queued_s=round(queued_s, 6),
            downstream_offset_s=self._downstream_offset_s,
            method=method,
            clauses=kept_clauses,
        )

    def _words_played(self, clause: _Clause, played: float) -> tuple[list[str], list[str]]:
        """Words whose end is at or before the played position. Words after it were not fully heard."""
        kept: list[str] = []
        lost: list[str] = []
        for timing in clause.word_timings or ():
            if clause.start_s + timing.end_s <= played:
                kept.append(timing.word)
            else:
                lost.append(timing.word)
        return kept, lost
