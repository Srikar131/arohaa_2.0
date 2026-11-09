# P0-B2-F1: Two grant fixes found by the P0-B5 proofs

**Owner:** Role 04 (Senior Backend Engineer)
**Worktree:** `D:\arohaa 2.0 ai\.claude\worktrees\r04-grant-fixes`, branch `r04-grant-fixes`, from `main`. Work only there.
**Read:** the grant section of `packages/database/migrations/001_init_arohha_schema.sql` (from about line 1330), the existing tests in `packages/database/tests/` that cover grants, and `engineering/decisions/ADR-007-erasure-and-consent.md` sections 5 and 11. You do not need the other documents for this task.
**May change:** `packages/database/migrations/001_init_arohha_schema.sql` (only the grants named below) and `packages/database/tests/` (new or extended tests).
**May not change:** anything else.
**Spending:** none.

## Goal

The real-database proofs for P0-B5 found two grants that do not match the rest of the schema. Fix both.

### 1. `tenant_phoneme_lexicons`: the runtime role can update `tenant_id`

```sql
GRANT SELECT, INSERT, UPDATE, DELETE ON tenant_phoneme_lexicons TO arohha_app;
```

The table-level `UPDATE` includes `tenant_id`, and every other tenant-owned table leaves the tenant column out of the runtime role's update rights. Row-level security still refuses a move to another tenant, so this is defence in depth, but the schema must be consistent. Use a column-level grant for the columns a tenant may edit, following the pattern already in the file.

### 2. `mcp_tool_invocations`: erasure cannot wipe it

The table has an erased state (`pii_erased_at`, and `ck_invocations_erased_state` requires `request_redacted` and `response_mapped` to be NULL once it is set), but no role can write those columns:

```sql
GRANT SELECT, INSERT ON mcp_tool_invocations TO arohha_app;
GRANT SELECT ON mcp_tool_invocations TO arohha_platform;
```

Give `arohha_platform` update rights on exactly the columns the erased state needs, and nothing more, the way the other erased-state tables do. Check that a real `UPDATE` run as `arohha_platform` works through row-level security, not just that the grant exists. `arohha_app` must not gain update rights on this table.

## Acceptance tests (paste real output)

1. A test showing `arohha_app` cannot update `tenant_id` on `tenant_phoneme_lexicons`, and can still update the columns a tenant legitimately edits.
2. A test showing `arohha_platform` can write the erased state on `mcp_tool_invocations`, and cannot change any other column on it.
3. All of `pytest -m stack` for `packages/database` passes on the real data stack, with counts.
4. Ruff and mypy pass for `packages/database`.

## How to run

The `data` stack is already up, and the heavy-step lock is held for this work. Do not stop, restart or rebuild it, and do not start other containers. From `packages/database` in your worktree:

`AROHHA_STACK_ENV_FILE="D:/arohaa 2.0 ai/infra/docker/.env.local-stack" uv run --frozen --package arohha-database pytest -m stack -q -p no:cacheprovider`

Check first how the tests apply the migration, and confirm they use your worktree's copy of the file. Run one process at a time. Free memory is under 1 GB.

Commit to your branch in small commits with clear messages and no AI attribution. Do not merge to `main`.
