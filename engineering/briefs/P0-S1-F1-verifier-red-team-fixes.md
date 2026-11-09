# P0-S1-F1: Fix every Red-Team finding on the verifier

**Owner:** Role 02 (Senior AI Engineer)
**Worktree:** `D:\arohaa 2.0 ai\.claude\worktrees\r02-verifier-fixes`, branch `r02-verifier-fixes`, from `main`, with the Red-Team's attack tests merged in. Work only there.
**Read:** `engineering/red-team/P0-part1-report.md` in full; section I of `engineering/spec-corrections.md` (SC-244 to SC-264), which holds the Chief Architect's ruling on each finding; Doc 03; the corrections each finding cites (SC-029 to SC-038, SC-064, SC-221, SC-224); `engineering/designs/zero-guess-verifier.md`.
**May change:** `apps/voice-orchestrator/pipeline/`, `apps/voice-orchestrator/tests/`, `engineering/designs/zero-guess-verifier.md`, `engineering/review/telugu-hindi-language-review.md`, a new folder `engineering/spikes/s1-verifier-replay/`, and for RT-24 only `scripts/production_mock_gate.py` and its test in `tests/test_production_mock_gate.py`.
**May not change:** `tests/adversarial/`, which the Red-Team owns; `packages/shared-schemas/`; the migration. If a contract has to change, stop and report what.
**Spending:** none. No vendor calls, and no Docker.

## Goal

The founder's ruling (FR-27) is that any verifier edge case is fixed first, so that the Red-Team passes 100%, before Wave 1 starts. The Red-Team suite currently shows 158 failed and 617 passed. Fix the product so the failures go away. Never weaken a test to get a pass.

The two directions matter equally. A false claim must never reach the caller, and a true answer must not be blocked: every wrong block sends a caller to a human or a script.

## Work, in order

1. **The eight BLOCKERs:** RT-01, RT-02, RT-03, RT-05, RT-06, RT-07, RT-10, RT-12.
2. **The MAJORs:** RT-04, RT-08, RT-09, RT-11, RT-13 to RT-20.
3. **The MINORs:** RT-21, RT-22, RT-23, RT-24.
4. **The rulings on the spec gaps:** SC-256 (GAP-1), SC-258 (GAP-3), SC-259 (GAP-4), SC-260 (GAP-5), SC-255 (GAP-6). GAP-2 stays as it is (SC-257).

SC-256 adds `recent_item_ids` to the per-turn input. The turn loop supplies it in Wave 1, so the verifier takes it now as a parameter, with tests. Treat a missing value as no recent items, which fails closed.

The rulings set what must happen. How the code achieves it is yours. Where a ruling turns out to be wrong or impossible in code, stop and report it with an example, rather than quietly doing something else.

Update the design note with what changed. New language forms go on the review sheet for the founder's Telugu and Hindi reviewer.

## Tests you cannot edit

`tests/adversarial/test_spec_gaps_characterisation.py` asserts today's behaviour for the spec gaps, so the rulings above will make some of its cases fail. That is expected. Do not edit it. List exactly which cases changed and why, and the Red-Team will update them.

## Replay on real model output

Write a small script in `engineering/spikes/s1-verifier-replay/` that replays the recorded real-model turns through the verifier, before and after your fixes. The raw records are `engineering/spikes/s3-turn-latency/results/turns-*.jsonl`, with `header_line`, `first_clause_text`, `transcript`, `expected_status`, `ok` and `warmup`. Use only turns with `ok` true and `warmup` false: 619 turns, of which 54 are blocked today. The fixture the runs used is in the S2 and S3 harness code.

Report outcomes by reason before and after. Blocks should fall. For every turn still blocked, say whether the block is right.

## Acceptance tests (paste real output)

1. `tests/adversarial` from the worktree root, with counts. Everything passes, except any characterisation cases you listed.
2. The full suite for `apps/voice-orchestrator`, with counts.
3. The replay table, before and after.
4. Ruff and mypy pass for `apps/voice-orchestrator`, run the way `scripts/ci_local.py` runs them.
5. `verify` P50 and P95 from the performance test. Doc 03 targets under 0.5 ms. Say if your changes moved it.

## How to run

`uv sync --frozen` at the worktree root creates the environment, including `hypothesis`. Under FR-26, run a fast relevant subset while you work and the whole suites once at the end. Run one process at a time. A Docker stack and another agent are running on this machine, so free memory is limited. Do not touch Docker.

Commit to your branch in small commits with clear messages and no AI attribution. Do not merge to `main`.
