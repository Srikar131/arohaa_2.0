# P0-B3-F1: Billing and grant fixes from Red-Team Part 2

**Owner:** Role 04 (Senior Backend Engineer)
**Worktree:** `D:\arohaa 2.0 ai\.claude\worktrees\r04-part2-fixes`, branch `r04-part2-fixes`, from `main`, with the Red-Team's Part 2 tests merged in. Work only there.
**Read:** `engineering/red-team/P0-part2-report.md`, findings RT2-01, RT2-02 and RT2-07 to RT2-10; the rulings SC-266, SC-267 and SC-270 in section I of `engineering/spec-corrections.md`; `engineering/decisions/ADR-005-live-billing-and-balance-rebuild.md`. You do not need the other documents.
**May change:** `packages/database/` (migration, billing code, tests), `apps/api-gateway/settings.py` and its tests for RT2-10 only, and `engineering/decisions/ADR-005-live-billing-and-balance-rebuild.md`.
**May not change:** `tests/adversarial/`, which the Red-Team owns, or `apps/api-gateway/compliance/`, which is Role 09's. If `request_erasure` or another compliance call needs a change because of a grant, report exactly what.
**Spending:** none.

## Tasks

### 1. RT2-01, the rebuild can overstate the balance (BLOCKER), ruling SC-266

ADR-005's rebuild subtracts `(reserved_pulses + 1) x pulse_cost` per open call, from PostgreSQL's copy of `reserved_pulses`. A worker two renewals behind makes that overstate, and the Red-Team drove a prepaid wallet to -300 paise.

Make the rebuild subtract, per open call, the larger of the persisted `reserved_pulses` and the number of pulses the renewal schedule allows for the call's elapsed time, plus one. The schedule is one pulse at call start and renewals at 25 s, 55 s, 85 s and so on. A call therefore cannot have reserved more than the schedule allows, however far behind its persistence is.

Do not add a PostgreSQL dependency to the renewal path. Use the database's own clock for elapsed time, so that worker clock skew cannot understate it. Check which column reliably holds the call's start, and what happens when it is NULL. Correct ADR-005 so the guarantee and its mechanism are stated accurately, including the assumption that the worker writes the call row before its first reservation.

If the Red-Team's fixture gives a call more reserved pulses than its start time allows, so that the rule cannot pass its test, do not edit the test. Report it, and add your own test with a realistic start time. The Red-Team decides.

### 2. RT2-02, ruling SC-267

A schema constraint binding `PREPAID_WALLET` accounts to exactly 600 paise per minute. Postpaid custom rates stay possible.

### 3. RT2-07, RT2-08, RT2-09, RT2-10, ruling SC-270

- `arohha_platform` may move `mcp_tool_invocations.request_redacted` and `response_mapped` only to their erased state, and `pii_erased_at` is one-way. Use the simplest mechanism that enforces it, and check that the erasure path still works.
- `arohha_app` may not insert settlement money columns on `call_sessions`, or a finished `dpdp_erasure_requests` row. Use column-level insert grants, or whatever fits the pattern in the file. Check that everything which legitimately inserts into those tables still can.
- In production, `apps/api-gateway/settings.py` refuses a database login that is not `arohha_app`.

## Acceptance tests (paste real output)

1. From the worktree root, `tests/adversarial/part2` with `-m stack`: the findings above now pass. The four assigned to Role 09 (RT2-03, 04, 05, 06) will still fail: list them and say so.
2. All of `pytest -m stack` for `packages/database`, including the isolation suite, with counts.
3. All of `pytest -m stack` for `apps/api-gateway`, including the erasure proof, with counts.
4. Ruff and mypy pass for `packages/database` and `apps/api-gateway`, the way `scripts/ci_local.py` runs them.

Show that the RT2-01 test fails before the fix and passes after it.

## How to run

The `data` stack is up, and the heavy-step lock is held for this work. Do not stop, restart or rebuild the stack, and do not start other containers. `uv sync --frozen` at the worktree root creates the environment. Set `AROHHA_STACK_ENV_FILE="D:/arohaa 2.0 ai/infra/docker/.env.local-stack"`. Red-Team tests run as `uv run --frozen --package arohha-api-gateway pytest tests/adversarial/part2 -m stack -q -p no:cacheprovider`. Run one process at a time. Another agent is working on this machine.

Commit to your branch in small commits with clear messages and no AI attribution. Do not merge to `main`.
