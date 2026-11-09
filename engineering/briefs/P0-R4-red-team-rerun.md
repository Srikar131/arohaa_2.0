# P0-R4: Red-Team re-run on Phase 0

**Owner:** Role 10 (Red-Team Reviewer). A fresh, independent review.
**Worktree:** `D:\arohaa 2.0 ai\.claude\worktrees\r10-rerun`, branch `r10-rerun`, from `p0-integration`, which holds all Phase 0 fixes. Work only there.
**Read:** `engineering/red-team/P0-final-report.md`, for what was found and what would change the verdict; `engineering/spec-corrections.md`, especially FR-31, FR-37 and section I from SC-279 to SC-288, which override the documents; Docs 03, 05 and 13. Doc 13, `CLAUDE.md` and `.claude/` are not in git: read them from `D:\arohaa 2.0 ai`.
**May change:** `tests/adversarial/`, `tests/integration/`, `engineering/red-team/`
**May not change:** anything else. You write no feature code and fix nothing you find.
**Spending:** none. No real vendor calls.

## Goal

Decide whether Phase 0 can be signed off. A previous pass returned BLOCK. Fixes have been made since. Do not take them on trust: read each fix, and try to break what changed.

## Scope

1. **RT3-01 to RT3-11 and SG3-1 to SG3-4.** Each is closed by the code or carried by a written ruling.
2. **SC-279 to SC-288,** implemented as written, or the difference is a finding. SC-287 records limits that need the Wave 1 turn loop: you may say if one of them should not wait.
3. **Attack what changed.** The verifier's policy answers, price binding, hours spans and address numbers now block what they cannot positively confirm. Try to get a false claim past them, and check that true answers are still spoken. Over-blocking counts as much as under-blocking. Use the replay in `engineering/spikes/s1-verifier-replay/`. On billing: the rebuild's hold-back, `arohha_call_could_have_reserved`, and the pulse price guard.
4. **Mandatory attacks 1 to 5,** each with an explicit result.
5. **The numbers the founder will read** in `D:\arohaa 2.0 ai\engineering\founder-review-package.md` and `engineering/measurements.md`.

## How to classify

Write findings as in the earlier reports: severity, requirement with document and line or SC number, class (DEFECT, SPEC GAP, TEST ERROR), and evidence with exact input, actual output and the command to reproduce it. Doc 03:143 leaves paraphrase to QA, so say plainly whether a finding is a structural failure of a check or a new paraphrase of a word-list item, and classify it accordingly. State, with counts, what you attacked and could not break.

`tests/adversarial/part2/part2_support.py` may produce the same owner phone number as other fixtures depending on test order. A similar collision was found and fixed in `packages/database/tests`. Treat a failure from that as a test error, and fix it in your own file.

## Not in scope

The first full stack start, barge-in and `saaras:v4`. Items recorded as Wave 1 work in `engineering/STATUS.md`.

## Machine limits

The `data` stack is up, and the heavy-step lock at `D:\arohaa 2.0 ai\.claude\heavy.lock` is held for this work, so do not take or remove it. Do not stop, restart or rebuild the stack, and do not start other containers. Run one process at a time. Connections on this machine have stalled before, so commit as soon as each piece is ready.

`uv sync --frozen --all-packages` at the worktree root creates the environment. For stack tests set `AROHHA_STACK_ENV_FILE="D:/arohaa 2.0 ai/infra/docker/.env.local-stack"`.

- No stack, from the worktree root: `.venv/Scripts/python.exe -m pytest tests/adversarial --ignore=tests/adversarial/part2 -q -p no:cacheprovider`
- Real stack, from the worktree root: `uv run --frozen --package arohha-api-gateway pytest tests/adversarial/part2 -m stack -q -p no:cacheprovider`
- The owners' suites: `pytest -m stack` in `packages/database` and `apps/api-gateway`, and the whole suite in `apps/voice-orchestrator`.

## Deliverables

1. New attack tests in `tests/adversarial/`, each traceable to a requirement. Tests that show a real defect stay failing and are not marked as expected failures.
2. Sign-off report at `engineering/red-team/P0-rerun-report.md`, plain language first.
3. A verdict: **PASS** or **BLOCK** for Phase 0, and if BLOCK, exactly what would change it.

## Acceptance tests (paste real output)

1. The whole adversarial suite, with counts.
2. Mandatory attacks 1 to 5, each with an explicit result.
3. The full verifier suite and the 31-test isolation suite (FR-26), with counts.

Commit your tests and report to your branch in small commits with clear messages and no AI attribution. Do not merge to `main`.
