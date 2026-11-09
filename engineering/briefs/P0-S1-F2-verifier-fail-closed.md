# P0-S1-F2: Make the verifier fail closed

**Owner:** Role 02 (Senior AI Engineer)
**Worktree:** `D:\arohaa 2.0 ai\.claude\worktrees\r02-verifier-fixes`, branch `r02-verifier-fixes`, now merged with `p0-integration`, including the Red-Team's final tests and report. Work only there.
**Read:** `engineering/red-team/P0-final-report.md`, findings RT3-01 to RT3-09; rulings SC-279 to SC-283 in section I of `engineering/spec-corrections.md`.
**May change:** `apps/voice-orchestrator/pipeline/`, `apps/voice-orchestrator/tests/`, `engineering/designs/zero-guess-verifier.md`, `engineering/review/telugu-hindi-language-review.md`.
**May not change:** `tests/adversarial/`.
**Spending:** none. No Docker.

## Goal

The final Red-Team pass broke the earlier fixes with phrasings that were not on a list. Do not add those phrasings to the lists and stop there. Change the checks so that what is not positively confirmed is blocked. Adding a word is right only where a ruling says so, as with SC-283's native forms.

## Work, in order

1. **RT3-02, RT3-04, RT3-07 (SC-280).** Policy answers: recognised negative, deferral or escalation, or a verified claim of its own on another topic. Everything else is blocked. Naming an item must not switch the check off.
2. **RT3-01 (SC-279).** Apply SC-247 as written, with no dependence on `_SAME_PRICE_WORDS`. Look at how the S1-02 clause chunker (`engineering/spikes/s3-turn-latency/clause_chunker.py`) splits a comma, and make sure a split cannot hide the trailing item.
3. **RT3-03, RT3-05 (SC-281).** Two times in an hours clause always form a span in every launch language. Full-day claims are whole-day spans.
4. **RT3-06 (SC-282).** An address number beside an item is an address only after a location cue.
5. **RT3-08, RT3-09 (SC-283).**

Fail-closed changes can over-block. The Red-Team's true-answer tests, your own suite and the replay all guard that direction, so watch them closely.

## Acceptance tests (paste real output)

1. `tests/adversarial --ignore=tests/adversarial/part2` from the worktree root: 0 failed. If a test conflicts with a ruling, do not edit it. Report it.
2. The full `apps/voice-orchestrator` suite, with counts.
3. The replay on the 619 real-model turns: table by outcome against the current 46 blocked. Explain every turn whose outcome changed.
4. Ruff and mypy for `apps/voice-orchestrator`.
5. `verify` P50 and P95 from the performance test.

Run one process at a time. Commit in small commits as each piece works, with no AI attribution. Do not merge to `main`.
