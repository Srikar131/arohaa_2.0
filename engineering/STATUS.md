# Status

**Phase:** 0, not signed off. The Red-Team re-run (P0-R4, 2026-11-10) is BLOCK: every earlier finding is closed, but new attacks get past mandatory attacks 1 and 2. Report on branch `r10-rerun`, `engineering/red-team/P0-rerun-report.md`. Waiting on four founder decisions, section 11 of the founder package. Wave 1 does not start until the founder gives the go-ahead (FR-40). Waves 2 and 3 are not authorized.
**Last updated:** 2026-11-10

**Test spending:** ₹860.91 of the ₹2,500 cap (S2 ₹506.32, S3 ₹354.60). No open reservations. Under FR-32 the cap covers Phase 0 and Waves 1 to 3 together, in small smoke tests of 5 to 15 turns per check.

## Done
- Founder rulings, FR-01 to FR-40, and the spec audit (`engineering/spec-corrections.md`).
- All 6 vendor checks (`engineering/vendor-check/`).
- Architecture, service designs, decision records, sprint plan, cost model.
- P0-B1 monorepo: CI, web builds and contract lock pass. The `data` and `media` partial stacks are proven. The full stack has never started; it is in Wave 1's scope (SC-264).
- P0-B2 database migration and P0-B3 pulse engine, merged. The two grant fixes (P0-B2-F1) are merged.
- P0-B4 mock adapters and production gate, merged.
- P0-B5, merged: masked summary, consent ledger, tenant isolation 31 of 31 with 0 violations, erasure proof, erasure coverage of every table.
- P0-S1 verifier, merged, with the type cleanup.
- P0-S2 Gemini benchmark, merged.
- P0-S3 latency runs and write-up (`engineering/measurements.md`). `saaras:v4` was dropped by FR-19.
- P0-S4 phone routing, merged. Real carriers are not tested.
- `recipient_preferences` table (SC-237), merged.
- Red-Team Part 1 report: branch `worktree-agent-a71b5073c78102e88`, `engineering/red-team/P0-part1-report.md`. Not on `main`, because its failing tests would break CI until the fixes land. It is merged into `r02-verifier-fixes`.
- Rulings on every Red-Team finding: SC-244 to SC-264.
- Founder review package, with the verdict and rulings so far.

## In progress
| Piece | Owner | Where |
| :--- | :--- | :--- |
| P0-R4: Red-Team re-run on the combined fixes | Role 10 | Worktree `r10-rerun`, brief `engineering/briefs/P0-R4-red-team-rerun.md`. Uses the `data` stack, and the heavy-step lock is held for it |

The final Red-Team pass (P0-R3) returned BLOCK: `engineering/red-team/P0-final-report.md`, merged into `p0-integration`. All earlier findings are closed, and new attacks on the fixes failed 81 of 971 tests. The second round of fixes for those (P0-S1-F2 and P0-B3-F2) is merged into `p0-integration`.

Finished and merged into the integration branch, not yet on `main`: P0-S1-F1 verifier fixes (attack tests down from 158 failures to 17, all 17 characterisation cases the rulings changed; replay blocks 54 to 46), P0-B3-F1 billing and grant fixes, P0-B5-F2 compliance fixes, and SC-278's database guard on `VERIFIED`. Branch `p0-integration` keeps `main` green until the final Red-Team pass.

## Dropped or moved
- P0-S5 barge-in experiments and the repeat `saaras:v4` run: dropped from Phase 0 by FR-19. Barge-in is verified in Wave 1.

## Waiting on the founder
- Plivo KYC and number provisioning. Live dialing stays behind the gate until the founder confirms them (FR-33).
- The language review sheet goes to the founder's Telugu and Hindi reviewer when it is final.
- The remaining PROPOSED entries, listed in section 11 of the founder package.

## Next step
1. The fresh Red-Team pass re-runs everything, updates the 17 characterisation cases, and decides the three billing tests whose fixture or pinned number the rebuild fix affects.
2. If it passes, merge `p0-integration` and `r10-final` to `main`, update the founder package, bring the `data` stack down, tell the founder, and stop. Wave 1 waits for the founder's go-ahead (FR-40). Its plan is in `engineering/wave-1-plan.md`.

## Carried into Wave 1
- FR-38: the erasure function wipes or redacts the remaining 14 columns (with a narrow exception to the append-only `audit_logs`), and the spelling-generation and prompt fixes clear the 33 false blocks. The outbox relay honours `pii_erased_at`.
- FR-35: confirm the explicit-cache P95 before the 510-minute switch applies. FR-34's fee and FR-36's alert are built with billing and A04.
- `arohha_platform` has table-level update on `prosody_finetune_dataset`, including `tenant_id`. Narrow it.
- Erased-state columns have no one-way trigger on most tables, so the erasure role could write them back. Consider a guard.
- First full stack start, and the production images, so the image check in the mock gate runs.
- SC-271 to SC-274: columns that must hold no personal data, stranded reservations, net or gross on payments, a ledger row even when the caller hangs up during disclosure.
- The worker writes the call row before its first reservation, and renews on the schedule, which `reserve_pulse.lua` does not enforce (SC-266, ADR-005).
- `reserve_pulse.lua` takes its price from the caller, so a wrong prepaid price is stopped only at settlement. The worker reserves its first pulse only once the call is answered (SC-284), proves in its first acceptance test that it cannot reserve ahead of the schedule (SC-286), and stamps `settled_at` on every call end, including the compliance gate. Campaign and callback paths honour the restricted state.
- The turn loop gives the verifier per-turn state, so follow-up clauses after a correct answer stop being blocked (SC-287). Until then, 37 of 127 policy turns hit the script mid-answer.
- The turn loop supplies `recent_item_ids` (SC-256). S1-14 generates spellings and short forms (SC-275). The prompt fixes in SC-277.
- SRV_010 in the S3 fixture lexicon needs the short form `रूट कैनाल`, for `test_the_verifier_passes_a_full_range_kept_in_one_clause`.
- `arohha_platform` has table-level update on `prosody_finetune_dataset`.
- The API limits the restricted-read compliance path to `SUPERADMIN_COMPLIANCE`, and there is no dedicated compliance database role yet. `audit_logs.reason` is checked for numbers only until SC-271's validation lands.
- `billing_support.wipe_cluster` in the database tests uses `FLUSHALL`. Limit it to its own keys.
- For Wave 3 and Terraform: production Redis `maxmemory-policy` must be `noeviction`, and the database `REVOKE ... FROM PUBLIC` must be applied on RDS.

## Blockers
- Memory. Docker takes about 1.7 GB on this 8 GB machine.

## Resuming after an interruption
Work in progress is saved in `.claude/worktrees/`. The heavy-step lock is `.claude/heavy.lock`. If its holder has ended, and Docker is idle, remove it. Spike harnesses write to the shared ledger at `engineering/spikes/spend-ledger.csv` on `main`, so commit it after each paid run.
