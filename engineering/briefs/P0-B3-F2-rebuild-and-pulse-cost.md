# P0-B3-F2: The last rebuild gap and the per-call pulse price

**Owner:** Role 04 (Senior Backend Engineer)
**Worktree:** `D:\arohaa 2.0 ai\.claude\worktrees\r04-part2-fixes`, branch `r04-part2-fixes`, now merged with `p0-integration`, including the Red-Team's final tests and report. Work only there.
**Read:** `engineering/red-team/P0-final-report.md`, findings RT3-10 and RT3-11; rulings SC-284 and SC-285 in section I of `engineering/spec-corrections.md`.
**May change:** `packages/database/` and `engineering/decisions/ADR-005-live-billing-and-balance-rebuild.md`.
**May not change:** `tests/adversarial/`.
**Spending:** none.

## Tasks

1. **RT3-10 (SC-284).** `open_call_reservations_paise` must hold back every call with `settled_at IS NULL`, whatever its status or persisted count, so a finished and unsettled call with no persisted pulses is counted. Over-subtraction only errs low. Check that the reconciler and the true-up still end at the exact ledger balance.
2. **RT3-11 (SC-285).** A prepaid call's `pulse_cost_paise` is exactly 300, enforced by the database, and `arohha_app` cannot choose it. Check everything that legitimately writes that column, including postpaid custom rates and the seed data.

## Acceptance tests (paste real output)

1. `tests/adversarial/part2 -m stack` from the worktree root: 0 failed.
2. All of `pytest -m stack` for `packages/database`, including isolation, and for `apps/api-gateway`, with counts.
3. Ruff and mypy for `packages/database`.

Show that the RT3-10 test fails before the fix and passes after it. The `data` stack is up and the heavy-step lock is held for this work, so do not stop it or start containers. Run one process at a time. Commit in small commits as each piece works, with no AI attribution. Do not merge to `main`.
