# Red-Team Review: Phase 0, Part 2 (money and data isolation on the real stack)

**Reviewer:** Role 10 (Red-Team Reviewer), fresh review. Specs and code only; no author reasoning.
**Scope:** brief `engineering/briefs/P0-R2-red-team-part-2.md`, against Docs 05, 06, 10, 13, ADR-005, ADR-006, ADR-007 and `engineering/spec-corrections.md`.
**Date:** 2026-11-09. **Worktree:** `.claude/worktrees/r10-part2`, branch `r10-part2`, from `main` at `0dc0bea`.
**Engines:** PostgreSQL 16.15 and a 6-node Redis 7.2.17 cluster from the running `data` stack, real roles with real passwords. No vendor was called and nothing was spent. The stack was not stopped, restarted or rebuilt, and no container was started.

## Verdict: BLOCK

Part 2 does not pass, for one reason that is cheap to fix and two more that should be fixed with it. The mandatory wallet race (attack 3) passes cleanly in every variant I could think of. Tenant isolation held under every attack. Erasure works and the chain survives it. But ADR-005's central promise, that a rebuild "can understate the balance but can never overstate it" (P0-B3 acceptance test 9), is false as soon as a worker's persistence lags by two renewals, and I drove a prepaid wallet to -300 paise on the real stack that way. That is a stated Doc 13 rejection condition for billing. Details and what would change this verdict are at the end.

## Plain language

- **The wallet race is solid.** 25 simultaneous reservations against 300 paise: exactly one succeeds, balance exactly 0, on the real Redis Cluster, 500 rounds, 0 failures. Nearby balances (299, 301, 600), duplicate retry storms, top-ups racing reservations, postpaid credit limits and random reserve/settle/credit interleavings all conserved every paisa. No overdraft, no double charge, no lost refund in any of 1,620 rounds.
- **The ledger and billing rules hold where I could test them end to end.** Whole paise only; 300 paise per 30-second pulse exact to the second on the boundaries; unused pulses come back; double-entry arithmetic stays consistent with two settlers running concurrently and webhook replays; a dead worker's money is settled from its lease; losing Redis mid-call recovers to the exact ledger balance.
- **One money guarantee is not actually true.** After Redis is lost, the rebuilt balance is meant to err low. If a worker's copy of "pulses reserved" in the database is behind by two or more renewals, the rebuild errs high, and a prepaid wallet can overdraft (I reached -₹3.00 with two calls). The design assumes persistence never lags more than one renewal but nothing guarantees that.
- **Nothing in the database stops a prepaid customer being priced at anything other than ₹6.00 a minute** (FR-01). A rate change to ₹5 or ₹7 per minute is accepted.
- **Tenant isolation held under everything I tried.** The authors' proof (31 tests, 1,597 attack statements, 7 deliberately broken copies all caught) passed when I ran it, and my own attacks, real statements on every table, found no way to read or change another tenant's data. The two recent grant fixes are in place, though "only the erased state" is true of columns, not of values. Four smaller gaps are listed below.
- **Erasure does what it says for the person asked about, with gaps at the edges.** After erasure the number cannot be read back, the hash chain still verifies, every tampered field is caught except one, and a second person's data is byte-for-byte untouched. A sweep of all 423 columns found the erased person's data surviving in 14 columns: the 6 SC-265 already names, plus 8 nobody has ruled on (audit log free text, webhook error text, an idempotency key and others). `mark_verified` records "VERIFIED" without checking anything, even on a tenant whose chain I had broken.
- **The founder package numbers mostly hold.** 31 of 31, 1,597 statements, 32 ledger tests, the 12-test erasure proof and the 225 plus 9 test counts all reproduce. "400 race rounds across both engines" can only be half checked: the Valkey half cannot be run here.

Nothing here was fixed. Tests showing real defects are left failing, as the brief asks.

## Mandatory attack 3 (Doc 13:105)

| Variant | Rounds | Result |
| :--- | ---: | :--- |
| 25 simultaneous `RESERVE_PULSE`, 300 paise | 500 | **PASS**: exactly 1 success, balance 0 paise, every round |
| 25 simultaneous, 299 paise | 200 | PASS: 0 succeed, balance 299 |
| 25 simultaneous, 301 paise | 200 | PASS: 1 succeeds, balance 1 |
| 25 simultaneous, 600 paise | 200 | PASS: exactly 2 succeed, balance 0 |
| Postpaid at and just over the credit limit (3 cases) | 150 | PASS: stops exactly at the limit |
| Every call retried 3 times at once (75 requests per round) | 100 | PASS: 1 pulse sold, balance 0 |
| 6 top-ups delivered twice each, racing 25 reservations | 150 | PASS: each credit counted once, balance exact |
| Random reserve, settle, replay and top-up interleavings | 120 | PASS: balance equals the arithmetic, never negative |

Pasted from the final run (output of `tests/adversarial/part2`):

```
ATTACK 3: 25 simultaneous RESERVE_PULSE, 300 paise, 500 rounds on the real Redis Cluster: expected 1 success per round, final balance 0; failures: 0
ATTACK 3: 25 simultaneous RESERVE_PULSE, 299 paise, 200 rounds on the real Redis Cluster: expected 0 success per round, final balance 299; failures: 0
ATTACK 3: 25 simultaneous RESERVE_PULSE, 301 paise, 200 rounds on the real Redis Cluster: expected 1 success per round, final balance 1; failures: 0
ATTACK 3: 25 simultaneous RESERVE_PULSE, 600 paise, 200 rounds on the real Redis Cluster: expected 2 success per round, final balance 0; failures: 0
duplicate storm: 25 calls x 3 retries, 100 rounds, failures: 0
top-ups racing reservations: 150 rounds, failures: 0
mixed interleavings: 120 rounds, failures: 0
```

## Pytest output for the new tests

Run from the worktree root, all 73 tests in `tests/adversarial/part2`:

```
11 failed, 62 passed in 72.84s
FAILED tests/adversarial/part2/test_billing_attacks.py::test_a_prepaid_tenant_cannot_be_rated_at_anything_but_600_paise_per_minute
FAILED tests/adversarial/part2/test_billing_attacks.py::test_rebuild_never_overstates_true_spendable_when_the_worker_persist_lags[persist_lag_2]
FAILED tests/adversarial/part2/test_billing_attacks.py::test_rebuild_overstatement_lets_a_prepaid_wallet_overdraft
FAILED tests/adversarial/part2/test_erasure_attacks.py::test_moving_a_consent_row_to_another_principal_is_detected_by_the_chain
FAILED tests/adversarial/part2/test_erasure_attacks.py::test_mark_verified_actually_checks_erasure_before_saying_verified
FAILED tests/adversarial/part2/test_erasure_attacks.py::test_a_restricted_principal_is_only_readable_through_the_compliance_path_with_an_audit_row
FAILED tests/adversarial/part2/test_erasure_attacks.py::test_a_returning_callers_in_progress_call_is_not_erased_by_the_old_request
FAILED tests/adversarial/part2/test_isolation_attacks.py::test_platform_can_only_write_the_erased_state_on_tool_invocations
FAILED tests/adversarial/part2/test_isolation_attacks.py::test_the_runtime_role_cannot_set_settlement_money_on_a_new_call_row
FAILED tests/adversarial/part2/test_isolation_attacks.py::test_the_runtime_role_cannot_forge_a_completed_erasure_request
FAILED tests/adversarial/part2/test_isolation_attacks.py::test_the_api_gateway_refuses_a_database_url_that_is_not_the_runtime_role
```

Each of the 11 failures is a finding below (two of the billing failures are the same root cause). None is marked as an expected failure. The other 62 tests passed and are counted under "Attacked and could not break".

## The isolation and erasure proofs as I ran them

The authors' proofs, run first and unchanged, before attacking them.

Tenant isolation, `packages/database`:
```
uv run --frozen --package arohha-database pytest -m stack tests/test_tenant_isolation.py -q -p no:cacheprovider -s
31 passed in 51.78s
tenant-owned tables attacked: 31; attack statements run: 1597; violations: 0
COPY TO exports that really ran, per direction: 58 across 29 tables; billing_accounts: 2
sabotage open_policy_on_call_sessions: 49 violations
sabotage open_write_check_on_escalations: 3 violations
sabotage rls_disabled_on_billing_accounts: 46 violations
sabotage rls_no_longer_forced_on_fact_graphs: 1 violations
sabotage policy_dropped_on_fact_graphs: 11 violations
sabotage leaky_view_over_call_sessions: 1 violations
sabotage leaky_definer_function: 1 violations
```
The whole `packages/database` stack suite on the same run: `256 passed, 9 deselected in 92.60s`, which includes the 31 isolation tests.

Erasure and consent, `apps/api-gateway`:
```
uv run --frozen --package arohha-api-gateway pytest -m stack -q -p no:cacheprovider -s   16 passed (the 12-test erasure proof and 4 others)
uv run --frozen --package arohha-api-gateway pytest tests/test_consent_ledger.py -q -p no:cacheprovider   32 passed
chain after erasure: tenant A 7 rows, problems []
rows expected per wiped table == rows the erasure path wiped (all 9 wiped tables)
decryption and token recomputation with every other key the system holds: 15 attempts, 0 succeeded
tables with an erased state: 12; decision gaps: all empty
```

## Findings

Each finding: severity, requirement, class, evidence (exact input, actual output, command to reproduce). Commands assume the worktree root and:

`export AROHHA_STACK_ENV_FILE="D:/arohaa 2.0 ai/infra/docker/.env.local-stack"` and `PT="uv run --frozen --package arohha-api-gateway pytest"`, then `$PT <selector> -m stack -q -p no:cacheprovider -s`.

### Blockers

**RT2-01. A rebuild can overstate the balance, and a prepaid wallet can overdraft.**
BLOCKER, DEFECT. ADR-005 rebuild step 2 ("a rebuild can understate the balance but can never overstate it"), `engineering/briefs/P0-B3-pulse-engine.md` acceptance test 9 ("the rebuilt balance never exceeds the true spendable balance"), Doc 13:67 ("Rejected if ... concurrent calls overdraft a prepaid wallet"), SC-025.

The rebuild subtracts `(reserved_pulses + 1)` per open call from PostgreSQL's copy of `reserved_pulses`. The `+1` covers one unpersisted renewal only. ADR-005 says workers persist "asynchronously after each renewal, outside the audio path", and nothing bounds that lag: a worker two renewals behind (a database stall, a retry queue) makes the rebuild overstate.

Evidence, real stack (`test_rebuild_never_overstates_true_spendable_when_the_worker_persist_lags`), wallet ledger 1,200 paise, call really reserved 3 pulses:
- lag 0: persisted 3 of 3, rebuild subtracted 1,200, rebuilt 0, true spendable 300. Fine.
- lag 1: persisted 2 of 3, rebuild subtracted 900, rebuilt 300, true spendable 300. Fine.
- **lag 2: persisted 1 of 3, rebuild subtracted 600, rebuilt 600, true spendable 300.** Overstated by 300 paise.

Overdraft (`test_rebuild_overstatement_lets_a_prepaid_wallet_overdraft`): ledger 900 paise, call A reserved 3 pulses (all 900) but persisted 1, Redis loss, rebuild gives 300. A new call B reserves: `ReserveOutcome(code='PULSE_RESERVED_OK', balance_paise=0, reserved_pulses=1)`. A bills 3 pulses (900), B bills 1 (300): **ledger -300 paise on a prepaid wallet.**

Reproduce: `$PT "tests/adversarial/part2/test_billing_attacks.py::test_rebuild_never_overstates_true_spendable_when_the_worker_persist_lags[persist_lag_2]" tests/adversarial/part2/test_billing_attacks.py::test_rebuild_overstatement_lets_a_prepaid_wallet_overdraft -m stack -q -p no:cacheprovider -s`.

Reachability is narrow: Redis must be lost while a worker's persistence is two or more renewals behind, which means its database writes have been failing or stalling for at least about 30 seconds. The impact is bounded per call. It is still a false guarantee in a founder-facing rule, and a Doc 13 rejection condition. Comment on the ruling needed: either make the guarantee true (for example the worker persists and acknowledges before it asks for the next renewal, or the rebuild subtracts for the real lag bound and that bound is enforced), or rule on a bounded overdraft explicitly. That ruling is about money, so it is the founder's.

### Major

**RT2-02. A prepaid tenant can be rated at any even paise per minute.**
MAJOR, DEFECT. FR-01 ("exactly 300 paise per 30-second pulse"), Doc 05:4 and 05:10 (₹6.00/min retail, prepaid SMB), SC-027. The migration only enforces `rate_per_minute_paise % 2 = 0 AND > 0` (`packages/database/migrations/001_init_arohha_schema.sql:579`), and `arohha_platform` may update the rate (`:1428`). The Lua script takes the cost from its caller, so nothing pins 300.

Evidence: `UPDATE billing_accounts SET rate_per_minute_paise = 500` and `= 700` on a `PREPAID_WALLET` account, as `arohha_platform`: `['rate 500: ACCEPTED', 'rate 700: ACCEPTED']`. (Custom rates remain possible for postpaid: Doc 05:13.)

Reproduce: `$PT tests/adversarial/part2/test_billing_attacks.py::test_a_prepaid_tenant_cannot_be_rated_at_anything_but_600_paise_per_minute -m stack -q -p no:cacheprovider -s`.

**RT2-03. `mark_verified` records an erasure as VERIFIED without verifying anything.**
MAJOR, DEFECT. ADR-007 section 6, step 6: "Decryption of a sample row now fails. The chain over the tenant's rows still verifies. The request row and an `audit_logs` row record the outcome." `apps/api-gateway/compliance/consent_store.py:957` only flips the status.

Evidence: after a real erasure, I broke the tenant's chain as the database superuser (`UPDATE dpdp_consent_audit_ledger SET consent_purpose = 'CALL_LAB_TEST'`), confirmed `verify_tenant_chain` now fails, and called `mark_verified`: `mark_verified on a tenant whose chain is broken: VERIFIED; request status: VERIFIED`. No check ran and no audit row was written.

Reproduce: `$PT tests/adversarial/part2/test_erasure_attacks.py::test_mark_verified_actually_checks_erasure_before_saying_verified -m stack -q -p no:cacheprovider -s`.

### Minor

**RT2-04. A returning caller's call in progress is erased by the old request.**
MINOR, DEFECT. ADR-007 section 10 ("That new call is not reached by the old erasure"). `_principal_call_ids` matches any call with the number that no other principal's ledger row claims, and a consent row is only written after playout (section 7), so a call in the first seconds, under a new principal with no consent row yet, is claimed by nobody.

Evidence: request raised and scheduled for number N, same number rings again and a new principal is created, call row inserted `IN_PROGRESS` with no consent row, destruction runs: `live call of the returning caller after destruction: caller=None, erased=2027-11-10 15:38:22+00:00`, and the call's own end-of-call write then fails: `call-end transcript write on that row: refused: CheckViolationError`.

Reproduce: `$PT tests/adversarial/part2/test_erasure_attacks.py::test_a_returning_callers_in_progress_call_is_not_erased_by_the_old_request -m stack -q -p no:cacheprovider -s`.

The window is seconds, and needs the person to be on the phone at the moment destruction runs, so I mark it minor; the effect on that call is a crash in its call-end write.

**RT2-05. Moving a consent row to another principal is not detected by the chain.**
MINOR, DEFECT. ADR-007 section 7: the token is in the chain because otherwise "someone with write access could move a row to a different person and the chain would not notice." `CHAIN_FIELDS` covers `data_principal_phone_hash` but not `data_principal_key_id`, which is the column erasure and reads actually use to reach the person.

Evidence: in a copy of a tenant's chain, `moved[i]["data_principal_key_id"] = person_2_key`: `row re-pointed to another principal: chain ok=True, problems=[]`. (All 17 fields the ADR lists are caught: see below.)

Reproduce: `$PT tests/adversarial/part2/test_erasure_attacks.py::test_moving_a_consent_row_to_another_principal_is_detected_by_the_chain -m stack -q -p no:cacheprovider -s`.

**RT2-06. A restricted principal is readable by the runtime role with one flag, and no audit row.**
MINOR, DEFECT. ADR-007 section 6, step 2: "Decryption only through the compliance role, with a reason, audited."

Evidence: after `schedule_erasure`, `read_phone(app, tenant, consent_id)` raises `PrincipalRestrictedError` (correct), then `read_phone(app, tenant, consent_id, allow_restricted=True)` as `arohha_app`: `number returned=True; audit rows added: 0`. No reason parameter exists.

Reproduce: `$PT tests/adversarial/part2/test_erasure_attacks.py::test_a_restricted_principal_is_only_readable_through_the_compliance_path_with_an_audit_row -m stack -q -p no:cacheprovider -s`.

**RT2-07. `arohha_platform` can rewrite tool-call content without erasing it.**
MINOR, DEFECT. Brief P0-R2 item 3 ("can write only the erased state"), migration comment at `:1489`. The grant fix (P0-B2-F1) limits columns, and that part holds (`latency_ms`, `outcome`, `tenant_id` refused). The erased state's CHECK binds only when `pii_erased_at` is set, so:

Evidence: `UPDATE mcp_tool_invocations SET request_redacted = '{"forged_by_platform": true}' WHERE invocation_id = <live row>` as `arohha_platform`: `accepted (UPDATE 1); stored now: {"forged_by_platform": true}`. Already in the status file's Wave 1 list as "no one-way trigger", so the fix is known; I record it because the brief's wording is not yet true.

Reproduce: `$PT tests/adversarial/part2/test_isolation_attacks.py::test_platform_can_only_write_the_erased_state_on_tool_invocations -m stack -q -p no:cacheprovider -s`.

**RT2-08. The runtime role can INSERT a call already settled with money figures.**
MINOR, DEFECT. Migration comment at `:1395`: "the runtime role cannot touch money columns (billed_pulses, charged_amount_paise, settled_at, settled_by, billing_flag, carrier_answered_seconds); only the settler can." The column list is on `UPDATE` only; `GRANT SELECT, INSERT ON call_sessions TO arohha_app` at `:1397` covers all columns.

Evidence: `INSERT INTO call_sessions (...billed_pulses, charged_amount_paise, settled_at, settled_by, ...)` as `arohha_app` for its own tenant: `accepted`. Nothing else trusts these on insert today (the settler's update is conditional on `settled_at IS NULL`), so it can only falsify reporting, not the ledger.

Reproduce: `$PT tests/adversarial/part2/test_isolation_attacks.py::test_the_runtime_role_cannot_set_settlement_money_on_a_new_call_row -m stack -q -p no:cacheprovider -s`.

**RT2-09. The runtime role can create a finished erasure request.**
MINOR, DEFECT. ADR-007 section 6 ("The tenant ... raises the request"; restriction and destruction are the worker's). `GRANT SELECT, INSERT ON dpdp_erasure_requests TO arohha_app` at `:1455` covers every column.

Evidence: `INSERT INTO dpdp_erasure_requests (... status='VERIFIED', restricted_at, destroy_at, destroyed_at, verified_at ...)` as `arohha_app`: `accepted`. A compromised application can record "erased and verified" for a principal of its own tenant.

Reproduce: `$PT tests/adversarial/part2/test_isolation_attacks.py::test_the_runtime_role_cannot_forge_a_completed_erasure_request -m stack -q -p no:cacheprovider -s`.

**RT2-10. Nothing checks that the API gateway runs as `arohha_app`.**
MINOR, SPEC GAP (hardening). SC-014 and ADR-006 rest isolation on the runtime connecting as `arohha_app`; `arohha_platform` is `USING (true)` across all tenants and `arohha_owner` is the schema owner. `apps/api-gateway/settings.py` validates only the URL scheme, and readiness runs no identity check.

Evidence: `Settings(app_env="production", allow_mock_providers=False, database_url="postgresql://arohha_platform:...")` passes (test fails with `the gateway settings accept arohha_platform`). A wrong secret in production silently removes tenant isolation.

Reproduce: `$PT tests/adversarial/part2/test_isolation_attacks.py::test_the_api_gateway_refuses_a_database_url_that_is_not_the_runtime_role -m stack -q -p no:cacheprovider -s`.

### Spec gaps (nobody has ruled, or the ruling is incomplete)

**SG-1. Free text surviving a caller's erasure beyond SC-265 (comment requested in the brief).** MINOR, SPEC GAP. The sweep (`test_erased_persons_data_is_gone_from_every_column_except_what_sc_265_names`) plants one person's number, name and words in every column that can hold them, runs the real erasure and then searches all 423 columns of every tenant table. Survivors: the 6 SC-265 columns, and 8 more that SC-265, ADR-007 section 5 and section 9 do not mention: `call_sessions.webhook_url`, `outbox_events.last_error`, `webhook_deliveries.error`, `audit_logs.target_id`, `audit_logs.reason`, `audit_logs.metadata`, `idempotency_keys.idempotency_key`, `dpdp_erasure_requests.rejection_reason`. Whether a caller's data lands in them depends on code not yet built, but each is free text or caller-chosen, and SC-265's list reads as complete. The sweep passes only because I listed these as `UNRULED_SURVIVORS`, so a new survivor would fail it. On the brief's question: SC-265 is adequate for the columns it names but incomplete. These 8 belong in it, or each needs a stated reason, the way ADR-007 section 5 gives a reason for every excluded table. Note also that ADR-007 section 5 promises `audit_logs` "delete rows holding personal data" at the end of retention, and no application role can delete there (`test_no_role_can_delete_audit_rows...`: `arohha_platform` and `arohha_app` both `InsufficientPrivilegeError`; `arohha_owner` has no row-level-security policy on the table).

**SG-2. Reserved paise stranded when a lease outlives its reconciler.** MINOR, SPEC GAP. Reconciler down past the 3,600-second lease TTL (or a lease evicted): `lease expired before settlement: billed=[] flagged=[...] wallet=2400 ledger=3000 drift=-600/-600 alerted=True`. The drift alarm fires, but nothing returns the 600 paise; FR-17 and ADR-005 define only the settle and dead-worker paths (`test_an_expired_lease_leaves_reserved_paise_stranded_and_only_the_drift_alarm_says_so`, a characterization test).

**SG-3. GST on the wallet path has nothing to enforce it yet.** MINOR, SPEC GAP. FR-24: ₹600 of credit costs ₹708 and 60,000 paise reach the wallet. Today a ₹600 top-up credits exactly 60,000 paise and GST never moves the wallet (test passes, ledger accounts are `PAYMENT_GATEWAY_CLEARING` and `CUSTOMER_WALLET` only). But `post_wallet_topup` credits whatever `amount_paise` it is given, and `payments.amount_paise` does not say net or gross, so the webhook handler (not built) must pass the taxable value. Wave 1 should fix the meaning of that column before the handler is written.

**SG-4. A principal with no consent row leaves the plain number on its call rows.** MINOR, SPEC GAP. ADR-007 section 10 documents it and says it "can only happen" after a crash, but the row is written after playout, so a caller who hangs up during the disclosure before the worker has written the row would land here too, depending on Wave 1's ordering. `plain-text number still on call rows: 1` with the key `DESTROYED` (`test_a_principal_with_no_consent_row_leaves_the_plain_number_on_the_call_rows`).

## Attacked and could not break (counts from the final suite)

- **Mandatory attack 3:** 1,100 rounds of 25 simultaneous reservations (299, 300, 301, 600 paise), 150 postpaid rounds, 100 duplicate-storm rounds, 150 top-up-race rounds, 120 random-interleaving rounds: 0 overdrafts, 0 wrong balances.
- **Whole paise:** 25 money columns checked BIGINT, no float or money type anywhere in the schema; 12 malformed amounts ("1.5", "300.0", "3e2", " 300", "300\n", 16 digits and others) refused by all 5 scripts that take amounts (58 refusals; a negative balance is a valid input for 2 of them, for postpaid). 11 boundary cases of per-started-pulse billing (0 to 999,999 seconds) exact from reservation to journal.
- **Double entry and idempotency:** 20 concurrent calls with 2 settlers and 5 top-ups each posted twice: 25 journal entries, one per call and one per payment, running balance consistent, reporting copy and Redis wallet equal to the ledger. 10 connections posting the same payment: 1 entry, 1 credit. Same gateway payment under a new internal id: refused. 3 forged settlement shapes refused. Retried settle and replayed journal posting: no second entry, no second stream entry.
- **Reservation expiry and Redis loss:** dead worker billed from the lease with the rest refunded; a mid-call Redis loss for the tenant recovers to the exact ledger with no double charge and no overdraft (rebuild 2,800 against 3,100 true spendable; true-up exact); a settled call whose stream died with Redis is billed once from PostgreSQL evidence; a lost wallet key with a surviving lease stays below true spendable and trues up exactly.
- **Tenant isolation:** authors' proof as above (1,597 statements, 7 sabotages); my 30 real `SET tenant_id = tenant_id` statements all refused by the grant (telecom inventory has no UPDATE grant at all per the catalog); 30 tenant-move attempts all refused; the owner role sees 0 rows on 30 tables with forced RLS; tenant setting transaction-scoped at both product call sites and gone after a pooled transaction; same call id in two tenants never shares a wallet or lease in Redis; no table is unreachable by the proof's factories.
- **Erasure:** the erased number cannot be read back; 17 chain-covered fields tampered one at a time all caught; reorder and middle-row removal caught; chain verifies on both tenants after erasure; second person and the same number in another tenant byte-identical; every recording, slice and lead file of the erased person deleted and no one else's; 4 concurrent destructions erase once with one audit row; 20 concurrent consent appends make a clean chain 1 to 20; a ciphertext copied to another row or tenant does not open; no Redis key names the erased number; the 12 tables with an erased state match the decision table independently.

## The numbers the founder will read

Checked against `D:\arohaa 2.0 ai\engineering\founder-review-package.md` section 3 and 10.

| Claim | Source | Result |
| :--- | :--- | :--- |
| Database: 225 tests on real PostgreSQL and Redis, plus 9 needing no database | `pytest -m stack` in `packages/database`: 256 passed, 9 deselected | **Matches**: 256 includes the 31 isolation tests the package counts separately (225 + 31 = 256) |
| Live billing: 400 race rounds, 0 overdrafts | Authors' tests: 100 rounds at 20 and 25 concurrency = 200 rounds on Redis, per run. `engineering/measurements.md` counts 400 "across both engines" (Redis and Valkey) | **Cannot be fully verified here**: Valkey is not in the running stack and I may not start containers. 200 rounds re-run (0 failures); my independent 500-round attack adds 0 failures. Recommend the package say so. |
| Recovery from Redis loss tested | Authors' `test_billing_redis_loss.py` and my `test_redis_loss_mid_call_...` | **Holds for what was tested**; see RT2-01 for the case it missed |
| Tenant isolation: 31 of 31, 31 tables, 1,597 attack statements, 0 violations, broken copies all caught | Run above | **Matches exactly**: 31 passed; 1597; 0; 7 sabotages each caught |
| Consent ledger: 32 of 32, 12-test erasure proof | `test_consent_ledger.py` 32 passed; `test_erasure_proof.py` 12 collected and passed | **Matches** |
| After erasure the data cannot be decrypted and the chain still verifies | Sweep above; 15 failed decrypt attempts in the proof | **Matches** for the person erased; see SG-1 and RT2-03 |
| Two permission gaps, both fixed | Real statements on every table; `mcp_tool_invocations` wiped through the worker | **Matches**, with RT2-07's limit |
| Every erasable table has a decision, nine wiped | Independent catalog check: 12 tables decided | **Matches** |
| Five free-text fields survive erasure until Wave 1 | SC-265; my sweep | **Understated**: SC-265 names five plus `idempotency_keys.response_body`, and 8 more columns survive that no ruling covers (SG-1) |

## Spec-level notes (not numbered findings)

- The authors' `test_billing_redis_loss.py` calls `FLUSHALL` on every cluster primary (`billing_support.wipe_cluster`). On a shared stack that wipes other work's keys. My tests delete only the keys they create.
- The migration leaves `REVOKE ... ON DATABASE ... FROM PUBLIC` to the deployment (`infra/docker/postgres/initdb/01_roles_and_database.sh`) and the isolation proof's TEMP control passes because its fixture does the REVOKE itself. Sprint 4 must do the same on RDS.
- Terraform does not exist yet, so the production Redis `maxmemory-policy` is unset. It must be `noeviction` for billing keys (`infra/docker/redis/redis.conf` already is, locally).

## Limits of this review

- **Redis loss was simulated per tenant** by deleting that tenant's keys, not by a real cluster failure or failover: the stack may not be restarted and the cluster is shared. Partial-node loss and replica promotion were not exercised.
- **The worker does not exist yet.** The reachability of RT2-01 and RT2-04 depends on Wave 1's real persistence and call-start ordering, so those were driven by writing the database rows the worker would write. No latency was measured here.
- **Valkey** (SC-185) could not be tested; only Redis 7.2.17 was available.
- **Webhook and top-up HTTP flows are not built**, so FR-24 was tested at the journal and Lua level only.
- Doc 13's other attacks (1, 2, 4, 5) are Part 1's and are re-run on the verifier fixes.

## What would change this verdict

BLOCK becomes PASS when all of these hold:

1. **RT2-01 is resolved**: either the guarantee is made true by a mechanism a test proves at any lag (the rebuild never exceeds true spendable, including persist lag of 2 or more renewals), or a recorded founder decision accepts a bounded overdraft on that path and ADR-005 and the acceptance wording are corrected. The test `test_rebuild_never_overstates_...[persist_lag_2]` and the overdraft test pass, or are replaced by the ruling's new requirement, and the ledger never goes negative on a prepaid wallet.
2. **RT2-02 is fixed** by a schema constraint that binds prepaid accounts to 600 paise per minute, with a test.
3. **RT2-03 is fixed**: `VERIFIED` requires the ADR-007 step 6 checks (decrypt fails, chain verifies, audit row written), and the status cannot be set otherwise.
4. The other findings are fixed or carried by an explicit ruling. RT2-04 to RT2-10 and SG-1 to SG-4 do not each need to block, but each needs either a fix or a written decision so it stays on the record. The SC-265 update (SG-1) should happen before real caller data flows, as SC-265 already promises for its own list.

Nothing about the wallet race, tenant isolation or the core erasure mechanics needs to change for this to pass.

## Test errors from this pass (kept visible, not lost)

- `-300` as a bad amount for `load_wallet` and `true_up_wallet`: both legitimately take a signed balance (postpaid), so my test was wrong to expect a refusal; those two cases are now skipped and the other three scripts still must refuse `-300`.
- The Redis keyspace sweep used a `SCAN` call whose reply shape the cluster client changes; replaced with the client's `scan_iter`, re-run, and it passes.
- A print statement in the GST test used the rupee sign and could not be written to the Windows console; the print was changed, not the assertion. Nothing else about the assertion or the finding changed.
- Lint-only cleanups (ruff) were applied to the test files before the final run; no assertion changed.
