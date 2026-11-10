"""Re-derive the all-clause replay figures that measurements.md and SC-287 quote.

``engineering/measurements.md`` and SC-287 cite a diagnostic "outside the repository": every recorded
model answer split by the S1-02 clause chunker, each clause verified, 1,338 clauses, 168 blocked, and 46
answer blocks after the first clause in 37 of the 127 policy turns. This script re-derives those
figures from committed code only, so the Red-Team re-run (P0-R4, scope item 5) can check them: the
committed replay (``engineering/spikes/s1-verifier-replay/replay_turns.py``) supplies the recorded
turns, the compiled maps and the per-turn context, and the S3 spike supplies the chunker.

It makes no vendor call and spends nothing. Run from the repository root:

    .venv/Scripts/python.exe tests/adversarial/replay_every_clause.py
"""

from __future__ import annotations

import importlib
import sys
from collections import Counter
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REPLAY_DIR = _REPO_ROOT / "engineering" / "spikes" / "s1-verifier-replay"
if str(_REPLAY_DIR) not in sys.path:
    sys.path.insert(0, str(_REPLAY_DIR))

replay: Any = importlib.import_module("replay_turns")  # puts the S3 spike and the verifier on sys.path
chunker: Any = importlib.import_module("clause_chunker")

ANSWER_BLOCKS = ("ANSWER_NOT_RECOGNISED", "ANSWER_CONTRADICTS_POLICY")


def clauses_of(text: str) -> list[str]:
    """Split a finished answer exactly as the stream would be split."""
    splitter = chunker.ClauseChunker()
    return [clause.text for clause in [*splitter.feed(text), *splitter.finish()]]


def spoken_part(record: dict[str, Any]) -> str:
    """The model's answer without its control header line."""
    text: str = record.get("llm_response_text") or ""
    return text.split("\n", 1)[1] if "\n" in text else text


def main() -> int:
    replay.use_utf8_console()
    maps = replay.build_compiled_maps()
    session = replay.SessionFacts()
    records = list(replay.recorded_turns())
    max_index = max(int(record["turn_id"].split("-", 1)[0]) for _path, record in records)
    history = replay.history_items_by_turn(maps, max_index + 1)

    clauses = 0
    blocked = 0
    reasons: Counter[str] = Counter()
    policy_turns: set[tuple[str, str]] = set()
    later_answer_blocks = 0
    turns_with_later_answer_blocks: set[tuple[str, str]] = set()
    for path, record in records:
        language = replay.LANGUAGE_MODES[record["language_mode"]]
        context = replay.VerifyContext(
            record.get("transcript") or "",
            replay.VERIFY_NOW_IST,
            language.language_code,
            recent_item_ids=history.get(record["turn_id"], frozenset()),
        )
        header_line = record.get("header_line") or ""
        key = (path.name, record["turn_id"])
        if record.get("intent") == "policy":
            policy_turns.add(key)
        for position, clause in enumerate(clauses_of(spoken_part(record))):
            clauses += 1
            result = replay.verify(header_line, clause, maps, session, context)
            if result.outcome in replay.PASS_LABELS:
                continue
            blocked += 1
            reasons[result.detail or result.outcome] += 1
            if result.detail in ANSWER_BLOCKS and position > 0 and record.get("intent") == "policy":
                later_answer_blocks += 1
                turns_with_later_answer_blocks.add(key)

    print(f"recorded turns: {len(records)}; clauses: {clauses}; blocked clauses: {blocked}")
    print(
        f"answer blocks after the first clause in policy turns: {later_answer_blocks}, "
        f"in {len(turns_with_later_answer_blocks)} of {len(policy_turns)} policy turns"
    )
    for name, count in reasons.most_common():
        print(f"  {count:4d}  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
