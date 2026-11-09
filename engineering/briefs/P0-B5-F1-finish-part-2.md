# P0-B5-F1: Finish Part 2 on real PostgreSQL

**Owner:** Role 09 (Compliance and Security Lead)
**Worktree:** `D:\arohaa 2.0 ai\.claude\worktrees\agent-a850daad9a74c89aa`, branch `worktree-agent-a850daad9a74c89aa`, already merged with `main` and so including the two grant fixes. Work only there.
**Read:** `engineering/briefs/P0-B5-compliance-review.md` (the original brief and its acceptance tests), `engineering/decisions/ADR-007-erasure-and-consent.md`, and the five uncommitted files in the worktree, which an earlier agent wrote before it was interrupted.
**May change:** `packages/database/tests/test_tenant_isolation.py`, `apps/api-gateway/compliance/`, `apps/api-gateway/tests/`, `engineering/designs/compliance.md`, `engineering/decisions/ADR-007-erasure-and-consent.md`
**May not change:** the migration. If it needs another change, stop and report exactly what.
**Spending:** none.

## Where it stands

Run on real PostgreSQL before the grant fixes:

- Tenant isolation: 1 failed, 30 passed, 1,597 attack statements, 3 violations. One was `tenant_phoneme_lexicons: the runtime role can change tenant_id`, which the migration now fixes. The other two were `billing_accounts ... COPY TO failed unexpectedly: InvalidColumnReferenceError('column "pulse_cost_paise" is a generated column')`, a bug in the test.
- Consent ledger: 32 passed.
- Erasure proof: 6 passed, with a recorded gap, `PLATFORM_WIPE_GAPS = {"mcp_tool_invocations"}`.

## Tasks

1. **Fix the `billing_accounts` test bug.** The COPY attack must really run against that table, with generated columns left out of the column list. Do not skip the table or the attack.
2. **Close the erasure gap.** `arohha_platform` can now write `request_redacted`, `response_mapped` and `pii_erased_at` on `mcp_tool_invocations`. Remove the allowance for it, wipe it in the erasure path, and show in the proof that one person's tool-call rows are wiped while another's are untouched.
3. **Close the coverage gap in ADR-007.** Section 6 wipes "the tables of section 5", and section 5 omits eight of the twelve tables that have an erased state, including `mcp_tool_invocations`. Decide table by table which ones a caller's erasure must reach. Record each decision and its reason in section 5, and make the erasure code match the ADR, with a test that fails if a table with an erased state is neither wiped nor explicitly excluded. If you cannot finish a table in this pass, say which and why. Do not report it as complete.

Do not weaken any test to get a pass.

## Acceptance tests (paste real output)

1. `pytest -m stack tests/test_tenant_isolation.py` from `packages/database`: 31 of 31, 0 violations, with the attack count.
2. The same test with `AROHHA_ISOLATION_SABOTAGE` set, showing that the broken policy is caught.
3. The whole of `pytest -m stack` for `apps/api-gateway`, including the erasure proof, plus `tests/test_consent_ledger.py`.
4. Ruff and mypy pass for `packages/database` and `apps/api-gateway`, the same way `scripts/ci_local.py` runs them.

## How to run

The `data` stack is up and the heavy-step lock is held for this work. Do not stop, restart or rebuild the stack, and do not start other containers. From `packages/database` in your worktree:

`AROHHA_STACK_ENV_FILE="D:/arohaa 2.0 ai/infra/docker/.env.local-stack" uv run --frozen --package arohha-database pytest -m stack tests/test_tenant_isolation.py -q -s -p no:cacheprovider`

From `apps/api-gateway`, use `uv run --frozen --with cryptography pytest ...` with the same environment variable. Run one process at a time.

Commit to your branch in small commits with clear messages and no AI attribution. Do not merge to `main`.
