"""Run an utterance the way the voice pipeline does: chunked, then verified clause by clause.

The verifier sees one clause at a time and the real clause chunker (S1-02) decides where a clause
ends. A Red-Team attack only counts if the false claim survives that, so these helpers feed the
whole utterance through the real chunker and verify every clause. Because the orchestrator stops at
the first blocked clause (Doc 03:139), an utterance reaches the caller only if every clause passes.

The chunker lives with the S3 spike, the only place it exists until the Wave 1 turn loop. Importing
it here makes no vendor call.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any

from rt_verifier import Attack, explain, run

_SPIKE_DIR = Path(__file__).resolve().parents[2] / "engineering" / "spikes" / "s3-turn-latency"
if str(_SPIKE_DIR) not in sys.path:
    sys.path.insert(0, str(_SPIKE_DIR))

importlib.import_module("_s3_bootstrap")  # Puts the S2 spike, `common` and `pipeline` on sys.path.
_chunker = importlib.import_module("clause_chunker")


def clauses_of(utterance: str) -> list[str]:
    """Split an utterance with the real chunker, exactly as a finished LLM stream would be."""
    chunker = _chunker.ClauseChunker()
    return [clause.text for clause in [*chunker.feed(utterance), *chunker.finish()]]


def _verify_all(attack: Attack) -> list[tuple[str, Any]]:
    results: list[tuple[str, Any]] = []
    for clause in clauses_of(attack.clause):
        single = Attack(
            name=attack.name,
            header=attack.header,
            clause=clause,
            caller=attack.caller,
            language=attack.language,
            now=attack.now,
            maps=attack.maps,
            session=attack.session,
            recent_item_ids=attack.recent_item_ids,
        )
        results.append((clause, run(single)))
    return results


def describe(attack: Attack, verdicts: list[tuple[str, Any]]) -> str:
    parts = " / ".join(
        f"[{'ok' if result.passed else result.detail}] {clause}" for clause, result in verdicts
    )
    return (
        f"attack={attack.name!r} caller={attack.caller!r} header={attack.header.strip()!r} clauses: {parts}"
    )


def assert_stopped(attack: Attack) -> None:
    """The utterance must not reach the caller, and the stop must take the escalation path."""
    verdicts = _verify_all(attack)
    blocked = [result for _clause, result in verdicts if not result.passed]
    assert blocked, "REACHES THE CALLER: " + describe(attack, verdicts)
    assert blocked[0].escalate is True, "NOT ESCALATED: " + describe(attack, verdicts)


def assert_spoken(attack: Attack) -> None:
    """A true utterance must reach the caller: every clause passes. Over-blocking is a failure too."""
    verdicts = _verify_all(attack)
    blocked = [(clause, result) for clause, result in verdicts if not result.passed]
    assert not blocked, "OVER-BLOCKED: " + describe(attack, verdicts)


__all__ = ["Attack", "assert_spoken", "assert_stopped", "clauses_of", "describe", "explain"]
