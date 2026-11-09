# P0-R2: Red-Team review of Phase 0, Part 2 (real database and Redis)

**Owner:** Role 10 (Red-Team Reviewer). This is a fresh, independent review.
**Worktree:** `D:\arohaa 2.0 ai\.claude\worktrees\r10-part2`, branch `r10-part2`, from `main`. Work only there.
**Read:** Docs 05, 06, 10 and 13, and `engineering/spec-corrections.md`, which overrides them wherever an entry is approved. Doc 13, `CLAUDE.md` and `.claude/` are not in git: read them from `D:\arohaa 2.0 ai`.
**May change:** `tests/adversarial/`, `tests/integration/`, `engineering/red-team/`
**May not change:** anything else. You write no feature code and you fix nothing you find.
**Spending:** none. No real vendor calls.

## Goal

Try to break the money and data-isolation parts of Phase 0 on real PostgreSQL 16 and the real Redis cluster, from the specifications and the code. Decide pass or block for Part 2. The authors' reasoning is deliberately not given to you. Tests the authors wrote, decision records and the founder review package are claims to attack, not facts to rely on.

## Scope of Part 2

1. **Mandatory attack 3, concurrent wallet race (Doc 13:105).** 25 simultaneous `RESERVE_PULSE` calls against a tenant holding exactly 300 paise. Exactly 1 succeeds and the balance ends at 0 paise. Run it on the real Redis cluster, repeatedly. Write your own version instead of relying on the existing tests, and also try nearby balances (299, 301, 600 paise) and concurrent top-ups.
2. **Billing.** Whole paise only and exactly 300 paise per 30-second pulse (FR-01). No floats anywhere in billing. Double-entry invariants. Idempotency and duplicates. Reservation expiry and return of unused paise. What happens when Redis is lost mid-call (ADR-005). GST never touches the wallet balance (FR-24).
3. **Tenant isolation.** Run the existing proof, then attack it. Tables, roles and policies come from the database catalog. Look for what the proof would not notice, for example a table it cannot reach or a control that passes for the wrong reason. Check that the two recent grant fixes hold: `arohha_app` cannot update `tenant_id` on any tenant-owned table, and `arohha_platform` can write only the erased state on `mcp_tool_invocations`.
4. **Consent ledger and erasure (ADR-007, SC-040, SC-207).** Erase a person, then try to recover their data by any route the database allows. Check that the hash chain still verifies and that tampering is detected. Check the table-by-table decisions in ADR-007 section 5 against the migration: is any table holding a caller's data neither wiped nor excluded for a stated reason? Check that a second person's data is untouched.
5. **The numbers the founder will read** about billing, isolation and erasure in `D:\arohaa 2.0 ai\engineering\founder-review-package.md`.

## Not in Part 2

- The Zero-Guess Verifier. Its fixes are in progress, and a later pass re-runs Part 1 on them.
- The first full stack start, which is in Wave 1's scope (SC-264).
- Known and recorded for Wave 1: SC-265. You may comment on whether that ruling is adequate.

## How findings must be written

The same as Part 1 (`engineering/briefs/P0-R1-red-team-review.md`): severity, requirement with document and line or SC number, class (DEFECT, SPEC GAP, TEST ERROR), and evidence with the exact input, the actual output and the command to reproduce it. Also state, with counts, what you attacked and could not break.

## Machine limits

The `data` stack (PostgreSQL 16 and a 6-node Redis cluster) is already up, and the heavy-step lock at `D:\arohaa 2.0 ai\.claude\heavy.lock` is held for this work, so do not take or remove it. Do not stop, restart or rebuild the stack, and do not start other containers. Run one process at a time. Another agent is working on this 8 GB machine, and free memory is under 1 GB.

`uv sync --frozen` at the worktree root creates the environment. For stack tests set `AROHHA_STACK_ENV_FILE="D:/arohaa 2.0 ai/infra/docker/.env.local-stack"`. The existing stack tests run from `packages/database` and `apps/api-gateway` with `uv run --frozen ... pytest -m stack -q -p no:cacheprovider`.

## Deliverables

1. Attack tests in `tests/adversarial/`, each traceable to a requirement. Tests that show a real defect stay failing and are not marked as expected failures.
2. Report at `engineering/red-team/P0-part2-report.md`, plain language first, then the findings.
3. A verdict: PASS or BLOCK for Part 2, and what would change it.

## Acceptance tests (paste real output)

1. Attack 3 with its explicit result and repeat count.
2. Pytest output for your new tests, with counts.
3. The isolation and erasure proofs as you ran them, with counts.

Commit your tests and report to your branch in small commits with clear messages and no AI attribution. Do not merge to `main`.
