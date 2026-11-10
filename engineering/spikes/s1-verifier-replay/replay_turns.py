"""Replay the recorded real-model turns of the S3 runs through the Zero-Guess verifier.

The S3 latency runs recorded what Gemini really produced for each synthetic call turn: the control
header, the first spoken clause and the caller's transcript. This script runs those records through
the verifier as it stands in this checkout, so the verifier can be compared before and after a change
on real model output and not only on hand-written cases. It makes no vendor call and spends nothing.

Only turns with ``ok`` true and ``warmup`` false count (619 turns over seven runs). The verifier gets
the same fixture the runs used: maps compiled from the S2 synthetic Fact-Graph, the fixed moment of
speech and the turn's language.

    python replay_turns.py run --label before       writes results/replay-before.json
    python replay_turns.py run --label after        writes results/replay-after.json
    python replay_turns.py compare results/replay-before.json results/replay-after.json

``recent_item_ids`` (SC-256) did not exist when the runs happened. When the verifier accepts it, the
replay supplies what the turn loop would have supplied: the items named in the turn's history,
recomputed from the S2 turn plan.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
_SPIKES = _HERE.parent
sys.path.insert(0, str(_SPIKES / "s3-turn-latency"))

import _s3_bootstrap  # noqa: E402, F401 (puts the S2 spike, `common` and `pipeline` on sys.path)
from pipeline.zero_guess_verifier import SessionFacts, VerifyContext, verify  # noqa: E402
from s3_config import LANGUAGE_MODES, use_utf8_console  # noqa: E402
from synthetic_call import VERIFY_NOW_IST, build_compiled_maps, plan_turns  # noqa: E402

RESULTS_DIR = _SPIKES / "s3-turn-latency" / "results"
OUT_DIR = _HERE / "results"

PASS_LABELS = ("PASSED", "ESCALATED")
_CONTEXT_FIELDS = {field.name for field in dataclasses.fields(VerifyContext)}


@dataclass(frozen=True)
class Replayed:
    run_id: str
    config: str
    turn_id: str
    language_mode: str
    intent: str
    history_kind: str
    expected_status: str
    transcript: str
    header_line: str
    clause: str
    recorded_outcome: str
    outcome: str
    detail: str | None
    span_text: str | None


def run_id_of(path: Path) -> str:
    return path.name.split("-", 2)[1]


def config_of(path: Path) -> str:
    return path.name.split("-", 2)[2].removesuffix(".jsonl")


def recorded_turns() -> Iterable[tuple[Path, dict[str, Any]]]:
    for path in sorted(RESULTS_DIR.glob("turns-*.jsonl")):
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                record = json.loads(line)
                if record.get("ok") is True and record.get("warmup") is False:
                    yield path, record


def history_items_by_turn(maps: Any, turn_count: int) -> dict[str, frozenset[str]]:
    """The items named in each planned turn's history: what the turn loop will supply (SC-256)."""
    items: dict[str, frozenset[str]] = {}
    for turn in plan_turns(turn_count):
        named: set[str] = set()
        for _role, text in turn.history:
            # A stored assistant turn starts with its header line; only the speech names items.
            spoken = text.split("\n", 1)[-1]
            named |= maps.items_named_in(spoken)
        items[turn.turn_id] = frozenset(named)
    return items


def replay() -> list[Replayed]:
    maps = build_compiled_maps()
    session = SessionFacts()
    records = list(recorded_turns())
    max_index = max(int(record["turn_id"].split("-", 1)[0]) for _, record in records)
    history_items = history_items_by_turn(maps, max_index + 1)
    replayed: list[Replayed] = []
    for path, record in records:
        language = LANGUAGE_MODES[record["language_mode"]]
        keywords: dict[str, Any] = {}
        if "recent_item_ids" in _CONTEXT_FIELDS:
            keywords["recent_item_ids"] = history_items.get(record["turn_id"], frozenset())
        context = VerifyContext(
            record.get("transcript") or "", VERIFY_NOW_IST, language.language_code, **keywords
        )
        header_line = record.get("header_line") or ""
        clause = record.get("first_clause_text") or ""
        result = verify(header_line, clause, maps, session, context)
        span_text: str | None = None
        if result.span is not None:
            span_text = clause[result.span[0] : result.span[1]]
        replayed.append(
            Replayed(
                run_id=run_id_of(path),
                config=config_of(path),
                turn_id=record["turn_id"],
                language_mode=record["language_mode"],
                intent=record["intent"],
                history_kind=record["history_kind"],
                expected_status=record["expected_status"],
                transcript=record.get("transcript") or "",
                header_line=header_line,
                clause=clause,
                recorded_outcome=record.get("verifier_outcome") or "",
                outcome=result.outcome,
                detail=result.detail,
                span_text=span_text,
            )
        )
    return replayed


def label_of(turn: Replayed | Mapping[str, Any]) -> str:
    """A turn's outcome: the block's detail code, or PASSED or ESCALATED."""
    if isinstance(turn, Replayed):
        outcome, detail = turn.outcome, turn.detail
    else:
        outcome, detail = turn["outcome"], turn["detail"]
    return detail if outcome not in PASS_LABELS and detail else outcome


def is_blocked(turn: Mapping[str, Any]) -> bool:
    return turn["outcome"] not in PASS_LABELS


def write_run(label: str) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    turns = replay()
    path = OUT_DIR / f"replay-{label}.json"
    payload = {
        "label": label,
        "recent_item_ids_supplied": "recent_item_ids" in _CONTEXT_FIELDS,
        "turns": [dataclasses.asdict(turn) for turn in turns],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    counts = Counter(label_of(turn) for turn in turns)
    blocked = sum(count for name, count in counts.items() if name not in PASS_LABELS)
    print(f"{label}: {len(turns)} turns, {blocked} blocked, written to {path}")
    for name, count in counts.most_common():
        print(f"  {count:4d}  {name}")
    disagreements = [
        turn for turn in turns if turn.recorded_outcome and turn.outcome != turn.recorded_outcome
    ]
    print(f"turns where the replay disagrees with the outcome recorded at run time: {len(disagreements)}")
    return path


def load(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _key(turn: Mapping[str, Any]) -> tuple[str, str, str]:
    return (turn["run_id"], turn["config"], turn["turn_id"])


def _markdown_row(cells: Sequence[object]) -> str:
    return "| " + " | ".join(str(cell).replace("|", "\\|").replace("\n", " ") for cell in cells) + " |"


def _one_line(text: str, limit: int = 120) -> str:
    collapsed = " ".join(text.split())
    return collapsed if len(collapsed) <= limit else collapsed[: limit - 1] + "…"


def compare(before_path: Path, after_path: Path) -> None:
    before = load(before_path)
    after = load(after_path)
    before_by_key = {_key(turn): turn for turn in before["turns"]}
    after_by_key = {_key(turn): turn for turn in after["turns"]}
    if set(before_by_key) != set(after_by_key):
        raise SystemExit("the two result files do not hold the same turns")

    before_counts = Counter(label_of(turn) for turn in before["turns"])
    after_counts = Counter(label_of(turn) for turn in after["turns"])
    print("### Outcomes by reason\n")
    print(_markdown_row(("Outcome", "Before", "After")))
    print(_markdown_row((":---", "---:", "---:")))
    names = sorted(set(before_counts) | set(after_counts))
    for name in names:
        print(_markdown_row((name, before_counts.get(name, 0), after_counts.get(name, 0))))
    print(
        _markdown_row(
            (
                "**Total blocked**",
                sum(before_counts[n] for n in before_counts if n not in PASS_LABELS),
                sum(after_counts[n] for n in after_counts if n not in PASS_LABELS),
            )
        )
    )
    print(_markdown_row(("Total turns", len(before["turns"]), len(after["turns"]))))

    newly_blocked = [
        (key, turn)
        for key, turn in after_by_key.items()
        if is_blocked(turn) and not is_blocked(before_by_key[key])
    ]
    print(f"\n### Blocked after the change that passed before: {len(newly_blocked)}\n")
    for key, turn in sorted(newly_blocked):
        print(f"- {key[2]} ({key[0]}): {label_of(turn)}: {_one_line(turn['clause'])}")

    still_blocked = [turn for turn in after["turns"] if is_blocked(turn)]
    print(f"\n### Every turn still blocked: {len(still_blocked)}\n")
    print(_markdown_row(("Run", "Turn", "Reason", "Span", "Header", "Clause", "Caller")))
    print(_markdown_row((":---",) * 7))
    for turn in still_blocked:
        print(
            _markdown_row(
                (
                    turn["run_id"],
                    turn["turn_id"],
                    label_of(turn),
                    _one_line(turn["span_text"] or "", 40),
                    _one_line(turn["header_line"], 120),
                    _one_line(turn["clause"], 110),
                    _one_line(turn["transcript"], 70),
                )
            )
        )


def main(argv: Sequence[str] | None = None) -> int:
    use_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="replay every recorded turn and save the outcomes")
    run_parser.add_argument("--label", required=True, help="name for the results file, such as before")
    compare_parser = commands.add_parser("compare", help="print the before and after tables")
    compare_parser.add_argument("before", type=Path)
    compare_parser.add_argument("after", type=Path)
    arguments = parser.parse_args(argv)
    if arguments.command == "run":
        write_run(arguments.label)
    else:
        compare(arguments.before, arguments.after)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
