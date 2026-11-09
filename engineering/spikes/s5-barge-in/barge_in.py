"""The two-tier barge-in state machine (Doc 02 §4, as corrected by SC-053, SC-160, SC-161 and SC-163).

Tier 1 (acoustic). Caller voice energy while the assistant is speaking ducks the assistant to -12 dB at once
(within 120 ms of the voice onset), without cancelling anything, so the caller feels heard.

Tier 2 (semantic). The caller's first partial transcripts decide, within 280 ms of the onset:

    * Backchannel ("hmm", "haan", "ok", "avunu", "achha"): restore to 0 dB and keep speaking.
    * True interruption (a negation token such as "ruko", "wait", "no", "kadhu", "nahi", or two or more
      words): flush the queued audio, cancel the LLM and TTS work, and truncate the assistant's transcript
      to what was played.
    * A single word that is neither stays undecided and waits for the next partial.

If nothing has decided by 280 ms, the rule falls on the safe side for the caller: if voice is still present,
the caller has been talking for 280 ms and it counts as a true interruption; if the voice already stopped, the
sound was noise or a breath, and the assistant restores.

The machine is purely logical: it takes events with timestamps and returns the actions to perform, so it can
be driven by a real pipeline or by a unit test. Word lists cover te-IN, hi-IN, en-IN, Tenglish and Hinglish in
native and Roman script (FR-12), normalized with the verifier's normalizer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Final

from s5_config import DECIDE_WITHIN_MS, TOKEN_WORD, normalize_word, tokenize

KIND_DUCK: Final = "duck"
KIND_RESTORE: Final = "restore"
KIND_INTERRUPT: Final = "interrupt"


#: Short acknowledgements that do not interrupt, in every launch language and script.
BACKCHANNEL_WORDS: Final = frozenset(
    normalize_word(word)
    for word in (
        # English
        "hmm",
        "mm",
        "mhm",
        "uh-huh",
        "ok",
        "okay",
        "yes",
        "yeah",
        "yep",
        "right",
        "sure",
        "fine",
        # Hindi and Hinglish
        "haan",
        "han",
        "ha",
        "haa",
        "ji",
        "achha",
        "acha",
        "accha",
        "theek",
        "thik",
        "हां",
        "हाँ",
        "हम्म",
        "जी",
        "अच्छा",
        "ठीक",
        "ओके",
        # Telugu and Tenglish
        "avunu",
        "sare",
        "ha",
        "hoo",
        "aa",
        "అవును",
        "సరే",
        "ఓకే",
        "హా",
        "హూ",
        "హమ్",
        "ఆ",
    )
)

#: Single words that always interrupt, in every launch language and script (Doc 02:105).
INTERRUPT_WORDS: Final = frozenset(
    normalize_word(word)
    for word in (
        # English
        "no",
        "wait",
        "stop",
        "hold",
        "sorry",
        # Hindi and Hinglish
        "ruko",
        "ruk",
        "rukiye",
        "nahi",
        "nahin",
        "mat",
        "नहीं",
        "रुको",
        "रुक",
        "रुकिए",
        "मत",
        # Telugu and Tenglish
        "aagu",
        "aagandi",
        "kadhu",
        "kaadu",
        "vaddu",
        "ledu",
        "వద్దు",
        "ఆగండి",
        "ఆగు",
        "కాదు",
        "లేదు",
    )
)


class Classification(Enum):
    BACKCHANNEL = "backchannel"
    TRUE_INTERRUPTION = "true_interruption"
    UNDECIDED = "undecided"


def classify_utterance(text: str) -> Classification:
    """Classify a partial transcript of what the caller said over the assistant."""
    words = [token.norm for token in tokenize(text) if token.kind == TOKEN_WORD]
    if not words:
        return Classification.UNDECIDED
    if any(word in INTERRUPT_WORDS for word in words):
        return Classification.TRUE_INTERRUPTION
    if all(word in BACKCHANNEL_WORDS for word in words):
        return Classification.BACKCHANNEL
    if len(words) >= 2:
        return Classification.TRUE_INTERRUPTION
    return Classification.UNDECIDED


@dataclass(frozen=True)
class Action:
    """Something the pipeline must do now."""

    kind: str
    reason: str


class _State(Enum):
    IDLE = "idle"
    SPEAKING = "speaking"
    DUCKED = "ducked"


@dataclass
class BargeInRecord:
    """Timing of one barge-in episode, on the clock of the caller of this machine."""

    onset_at: float
    duck_at: float
    decided_at: float | None = None
    decision: str | None = None
    decision_reason: str | None = None
    partials: list[str] = field(default_factory=list)


class BargeInMachine:
    """Feed events with their timestamps and perform the actions returned."""

    def __init__(self, *, decide_within_ms: float = DECIDE_WITHIN_MS) -> None:
        self._state = _State.IDLE
        self._decide_within_s = decide_within_ms / 1000.0
        self._voice_active = False
        self.current: BargeInRecord | None = None
        self.history: list[BargeInRecord] = []

    @property
    def state(self) -> str:
        return self._state.value

    def bot_started_speaking(self, now: float) -> list[Action]:
        if self._state is _State.IDLE:
            self._state = _State.SPEAKING
        return []

    def bot_stopped_speaking(self, now: float) -> list[Action]:
        """The assistant finished by itself. A pending episode ends without a flush."""
        if self.current is not None:
            self._finish(now, "ended", "assistant finished speaking")
        self._state = _State.IDLE
        return []

    def on_vad_onset(self, now: float) -> list[Action]:
        """Caller voice energy above the VAD threshold."""
        self._voice_active = True
        if self._state is not _State.SPEAKING:
            return []
        self._state = _State.DUCKED
        self.current = BargeInRecord(onset_at=now, duck_at=now)
        return [Action(KIND_DUCK, "voice onset while the assistant is speaking")]

    def on_vad_end(self, now: float) -> list[Action]:
        """Caller voice energy stopped."""
        self._voice_active = False
        return []

    def on_partial_transcript(self, text: str, now: float) -> list[Action]:
        """A partial ASR transcript of the caller's interruption."""
        if self._state is not _State.DUCKED or self.current is None:
            return []
        self.current.partials.append(text)
        classification = classify_utterance(text)
        if classification is Classification.BACKCHANNEL:
            return self._restore(now, "backchannel")
        if classification is Classification.TRUE_INTERRUPTION:
            return self._interrupt(now, "true interruption from the partial transcript")
        return []

    def on_tick(self, now: float) -> list[Action]:
        """Call regularly. Decides at the deadline if the partials have not."""
        if self._state is not _State.DUCKED or self.current is None:
            return []
        if now - self.current.onset_at < self._decide_within_s:
            return []
        if self._voice_active:
            return self._interrupt(
                now, f"no decision within {self._decide_within_s * 1000:.0f} ms while voice is active"
            )
        return self._restore(now, f"no decision within {self._decide_within_s * 1000:.0f} ms and voice ended")

    def _restore(self, now: float, reason: str) -> list[Action]:
        self._finish(now, Classification.BACKCHANNEL.value, reason)
        self._state = _State.SPEAKING
        return [Action(KIND_RESTORE, reason)]

    def _interrupt(self, now: float, reason: str) -> list[Action]:
        self._finish(now, Classification.TRUE_INTERRUPTION.value, reason)
        self._state = _State.IDLE
        return [Action(KIND_INTERRUPT, reason)]

    def _finish(self, now: float, decision: str, reason: str) -> None:
        record = self.current
        if record is None:
            return
        record.decided_at = now
        record.decision = decision
        record.decision_reason = reason
        self.history.append(record)
        self.current = None
