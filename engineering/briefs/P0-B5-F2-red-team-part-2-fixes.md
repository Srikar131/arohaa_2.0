# P0-B5-F2: Compliance fixes from Red-Team Part 2

**Owner:** Role 09 (Compliance and Security Lead)
**Worktree:** `D:\arohaa 2.0 ai\.claude\worktrees\p0-integration`, branch `p0-integration`. All Phase 0 fixes so far are merged there, including the Red-Team's tests. You are the only writer on it. Work only there.
**Read:** `engineering/red-team/P0-part2-report.md`, findings RT2-03 to RT2-06 and SG-1; the rulings SC-265, SC-268, SC-269 and SC-271 in section I of `engineering/spec-corrections.md`; `engineering/decisions/ADR-007-erasure-and-consent.md`. You do not need the other documents.
**May change:** `apps/api-gateway/compliance/`, `apps/api-gateway/tests/`, `engineering/decisions/ADR-007-erasure-and-consent.md`, `engineering/designs/compliance.md`.
**May not change:** `tests/adversarial/`, which the Red-Team owns; the migration. If you need a grant or a schema change, stop and report exactly what.
**Spending:** none.

## Tasks

1. **RT2-03, ruling SC-268.** `VERIFIED` is set only after the ADR-007 section 6 step 6 checks pass: decryption of a sample row fails, the tenant's chain verifies, and an `audit_logs` row is written. A failed check leaves the request unverified, and says why.
2. **RT2-04, ruling SC-269.** A call in progress is never reached by an older erasure, including a returning caller whose new principal has no consent row yet.
3. **RT2-05, ruling SC-269.** `data_principal_key_id` joins the chain fields, so moving a row to another principal is detected. Nothing is in production, so no existing chains need migrating. Update the ADR's field list.
4. **RT2-06, ruling SC-269.** A restricted person is readable only through the compliance path, with a required reason and an audit row. `allow_restricted=True` as the runtime role must no longer work.
5. **SG-1, rulings SC-265 and SC-271, in the ADR only.** Record the 14 columns and what the rulings say about each. Withdraw section 5's promise to delete `audit_logs` rows holding personal data, because under SC-271 those rows hold none. The column changes themselves are Wave 1 work.
6. **A consequence of the verifier fixes.** `apps/api-gateway/compliance/number_words.py` needs `నూటా` added to `_THREE_DIGIT_WORDS`, and `వేలా` and `velaa` added to `_ZERO_DIGIT_WORDS`. `tests/test_masked_summary.py::test_every_number_word_the_verifier_knows_is_known_here` fails until they are there.

Do not weaken any test to get a pass.

## Acceptance tests (paste real output)

1. From the worktree root, `tests/adversarial/part2 -m stack`: RT2-03, 04, 05 and 06 now pass. Three billing tests are expected to stay failing, for the Red-Team to decide: `test_rebuild_never_overstates_true_spendable_when_the_worker_persist_lags[persist_lag_2]`, `test_rebuild_overstatement_lets_a_prepaid_wallet_overdraft` and `test_redis_loss_mid_call_recovers_exactly_with_no_overdraft_and_no_double_charge`.
2. All of `pytest -m stack` for `apps/api-gateway`, including the erasure proof, and the whole non-stack suite for `apps/api-gateway`, with counts.
3. The tenant isolation proof from `packages/database`: 31 of 31, 0 violations.
4. Ruff and mypy pass for `apps/api-gateway`, the way `scripts/ci_local.py` runs them.

## How to run

The `data` stack is up, and the heavy-step lock is held for this work. Do not stop, restart or rebuild the stack, and do not start other containers. `uv sync --frozen --all-packages` at the worktree root creates the environment. Set `AROHHA_STACK_ENV_FILE="D:/arohaa 2.0 ai/infra/docker/.env.local-stack"`. Red-Team tests run as `uv run --frozen --package arohha-api-gateway pytest tests/adversarial/part2 -m stack -q -p no:cacheprovider`. Run one process at a time.

Commit in small commits with clear messages and no AI attribution, as soon as each piece works, in case of a connection stall. Do not merge to `main`.
