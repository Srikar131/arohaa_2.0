# Status

**Milestone:** 1, the first real call (`engineering/milestone-1-plan.md`). Step 0 is done except the merge to `main` and the worktree clean-up, which the founder runs.
**Last updated:** 2026-11-11. **Test spending:** ₹860.91 recorded so far. From now on up to ₹2,500 a month outside the GCP credit (FR-45).

## Done
- Phase 0, accepted by the founder on 2026-11-11 over the Red-Team re-run's block (FR-42). Rulings FR-01 to FR-45 are on one page in `engineering/spec-summary.md`.
- Phase 0 merged from `r10-rerun`, which holds `p0-integration` and `r10-final`. On 2026-11-11 the no-stack suites passed: API gateway 513, verifier 3,968, schema tools 245, database 10, root 1,120 with 138 tracked failures, plus lint, mypy, contract lock and drift, and the mock gate. The stack suites were last run on this code by the re-run on 2026-11-10: database 359, API gateway 46, wallet race 1,620 rounds with 0 overdrafts, isolation 31 of 31.

## In progress
Milestone 1 build on branch `m1-build`, one build-table row at a time, notes in `engineering/handover.md`. Rows 4 (fact-list loader) and 9 (answer templates) are built and smoke-checked without a database. Row 1 is half done: the Mumbai server (project `arohha2`, IP `8.234.78.146`) runs PostgreSQL and the Redis Cluster with the schema applied; LiveKit and the worker come with rows 2 and 3. Arohha's fact list is filled in and compiles on the server.

## Blocked
- **The fact loader's first database write** waits on two values from the founder: `TENANT_OWNER_MOBILE_E164` and `TENANT_FALLBACK_HUMAN_E164`.
- **The founder's tasks in the plan:** Plivo KYC and one number, and 20 GB of free disk. The founder named `arohha2` as the one GCP project, so row 3 turns on Vertex AI there; the key in `.secrets/gcp-vertex.json` belongs to `arohha-prod` and is to be replaced. Until KYC clears, the loop is tested through a browser call on LiveKit.
- **Memory:** about 1 GB free with no containers running. Docker's `data` stack needs about 1.7 GB more.

## Next step
Load the fact list on the server once the two numbers arrive. Then row 2 (phone in) and row 3 (voice loop).

## Known issues
None blocks a pilot on Arohha's own number.
- **Attacks 1 and 2 (RT4-01 to RT4-07).** New phrasings get a wrong price or a false "yes" past the verifier. Closed by the templates (FR-41). They must pass the Milestone 1 review before the number is published (FR-42).
- **140 tracked failing tests** in `tests/adversarial/carried_into_milestone_1.txt`, one block per finding RT4-01 to RT4-19 (SC-289). Each line goes when its fix lands. CI fails if a listed test starts passing or anything else fails.
- **Opening hours** (RT4-08, RT4-09, RT4-14, RT4-18, RT4-19) and **over-blocks of true answers** (RT4-06, RT4-10 to RT4-13, RT4-15, RT4-16): moved under templates by FR-41.
- **SG4-1:** a call that reserved pulses can be written as never answered. FR-43 adds `ENDED_LOW_BALANCE` and a database guard, in Milestone 1.
- **RT4-17:** switching to prepaid leaves unsettled calls at the old price. FR-44, deferred until billing modes are in scope.
- **The worker's billing duties:** write the call row before the first reservation, reserve only once answered, renew on schedule, pass the right price, and stamp `settled_at` on every call end (SC-266, SC-284, SC-286).
- **The turn loop:** per-turn state for the verifier (SC-287, first test the split time span), `recent_item_ids` (SC-256), spellings and prompt fixes (SC-275, SC-277).
- **Erasure:** 14 columns not yet wiped (FR-38), no one-way guard on erased-state columns, the outbox ignores `pii_erased_at`, and SC-271 to SC-274. Deferred by the plan.
- **Grants and tests:** `arohha_platform` can update `prosody_finetune_dataset` including `tenant_id`; there is no dedicated compliance database role; `billing_support.wipe_cluster` uses `FLUSHALL`; SRV_010 needs the short form `रूट कैनाल`; CI does not run `tests/adversarial/part2`.
- **Templates (row 9):** digits are spoken as digits, a percentage cannot be spoken (GST's 18 percent), a "no" must be a plain denial, and all Telugu and Hindi wording awaits the native review. Details in `engineering/handover.md`.
- **Not yet proven:** a full stack start, the production images since the latest fixes, barge-in, real carriers, Valkey, Telugu and Hindi phrasing by a native speaker.
- **For production:** Redis `maxmemory-policy noeviction` and `REVOKE ... FROM PUBLIC` on the managed database. The 15 open legal and vendor questions are in `engineering/spec-summary.md`.
