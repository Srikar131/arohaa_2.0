# Status

**Phase:** 0, accepted by the founder on 2026-11-11 (FR-42), over the Red-Team re-run's BLOCK. Mandatory attacks 1 and 2 are carried into Milestone 1, where templates close them (FR-41). Milestone 1 replaces Wave 1 (FR-45) and is defined by `engineering/milestone-1-plan.md` and the founder's new project instructions. Milestone 1 cannot be signed off, and no real caller can be reached, until attacks 1 and 2 pass a fresh Red-Team run on a fixed attack list agreed before it runs.
**Last updated:** 2026-11-11

**Test spending:** ₹860.91 of the ₹2,500 cap (S2 ₹506.32, S3 ₹354.60). No open reservations. Under FR-32 the cap covers Phase 0 and the build after it, in small smoke tests of 5 to 15 turns per check.

## Done
- Founder rulings, FR-01 to FR-45, and the spec audit (`engineering/spec-corrections.md`). FR-41 to FR-45 on 2026-11-11: templated factual answers, the Phase 0 sign-off, `ENDED_LOW_BALANCE`, the prepaid switch guard, and Milestone 1 in place of Wave 1. Decision record ADR-012; ADR-005 and ADR-011 updated.
- All 6 vendor checks (`engineering/vendor-check/`).
- Architecture, service designs, decision records, sprint plan, cost model.
- P0-B1 monorepo: CI, web builds and contract lock pass. The `data` and `media` partial stacks are proven. The full stack has never started.
- P0-B2 database migration and P0-B3 pulse engine, with the grant fixes (P0-B2-F1), the Part 2 fixes (P0-B3-F1) and the rebuild and pulse-price fixes (P0-B3-F2).
- P0-B4 mock adapters and production gate.
- P0-B5 compliance: masked summary, consent ledger, tenant isolation 31 of 31 with 0 violations, erasure proof, erasure coverage of every table, and the Part 2 fixes (P0-B5-F2).
- P0-S1 verifier, with the Red-Team fixes (P0-S1-F1) and the fail-closed fixes (P0-S1-F2).
- P0-S2 Gemini benchmark. P0-S3 latency runs and write-up (`engineering/measurements.md`). P0-S4 phone routing, local only.
- `recipient_preferences` table (SC-237).
- Red-Team: Part 1, Part 2, final pass and re-run, all in `engineering/red-team/`. Rulings on every finding: SC-244 to SC-290.
- Phase 0 merged from `r10-rerun`, which holds `p0-integration` and `r10-final`. The 140 re-run tests that show real defects stay in the suite, unchanged, as strict expected failures listed in `tests/adversarial/carried_into_milestone_1.txt` (SC-289). CI's no-stack root run: 1,120 passed, 138 expected failures, 0 failed.
- Founder review package, with the verdicts and every decision.

## In progress
Nothing. Milestone 1 starts under its plan and the founder's project instructions.

## Waiting on the founder
- Plivo KYC and number provisioning. Live dialing stays behind the gate until the founder confirms them (FR-33).
- The language review sheet goes to the founder's Telugu and Hindi reviewer when it is final, with the templates and the Red-Team's own Telugu and Hindi attack phrases (SC-290).
- The fixed attack list for attacks 1 and 2, drafted in Milestone 1, for the founder's written agreement before the Red-Team run (FR-42).
- The remaining PROPOSED entries, listed in section 11 of the founder package.

## Next step
1. Read `engineering/milestone-1-plan.md` and the new project instructions, and plan the first Milestone 1 pieces under them, with one owner and a brief each.

## Carried into Milestone 1
- **FR-41 templates.** Price, policy and opening-hours answers spoken only from verified templates in Telugu, Hindi and English, with Tenglish and Hinglish. Free text carries no number and no policy word. The verifier becomes a presence check on free text and a binding check on templates. The answer-selection contract changes through the Chief Architect first. See ADR-012 and the scope notes on FR-41.
- **FR-42 sign-off run.** Draft the fixed attack list from the four Phase 0 reports and the template design, a fresh Red-Team instance may propose additions, the founder agrees it in writing, then it is frozen. `tests/adversarial/carried_into_milestone_1.txt` must be empty before sign-off.
- **FR-43.** `ENDED_LOW_BALANCE` in the contract and the migration first. The database guard covers both SG4-1 cases, and the two SG4-1 characterisation tests are then updated to the ruling under FR-37's rule.
- **FR-44.** The database refuses a switch to prepaid while any of the account's calls is unsettled, retryable. RT4-17's two tests are the acceptance tests.
- CI's database step does not run `tests/adversarial/part2` (wallet race, billing, erasure and isolation attacks). The Red-Team runs it by hand. Add it as its own command (SC-289).
- FR-38: the erasure function wipes or redacts the remaining 14 columns (with a narrow exception to the append-only `audit_logs`). The spelling-generation and prompt fixes clear the 33 false blocks. Under FR-41 those answers are spoken through templates, and the Milestone 1 design shows how the 33 are cleared. The outbox relay honours `pii_erased_at`.
- FR-35: confirm the explicit-cache P95 before the 510-minute switch applies. FR-34's fee and FR-36's alert are built with billing and A04.
- `arohha_platform` has table-level update on `prosody_finetune_dataset`, including `tenant_id`. Narrow it.
- Erased-state columns have no one-way trigger on most tables, so the erasure role could write them back. Consider a guard.
- First full stack start, and the production images, so the image check in the mock gate runs.
- SC-271 to SC-274: columns that must hold no personal data, stranded reservations, net or gross on payments, a ledger row even when the caller hangs up during disclosure.
- The worker writes the call row before its first reservation, and renews on the schedule, which `reserve_pulse.lua` does not enforce (SC-266, ADR-005).
- `reserve_pulse.lua` takes its price from the caller, so a wrong prepaid price is stopped only at settlement. The worker reserves its first pulse only once the call is answered (SC-284), proves in its first acceptance test that it cannot reserve ahead of the schedule (SC-286), and stamps `settled_at` on every call end, including the compliance gate. Campaign and callback paths honour the restricted state.
- The turn loop gives the verifier per-turn state, so follow-up clauses after a correct answer stop being blocked (SC-287). Its first acceptance test is the split time span (SC-290). Until then, 37 of 127 policy turns hit the script mid-answer.
- The turn loop supplies `recent_item_ids` (SC-256). S1-14 generates spellings and short forms (SC-275). The prompt fixes in SC-277.
- SRV_010 in the S3 fixture lexicon needs the short form `रूट कैनाल`, for `test_the_verifier_passes_a_full_range_kept_in_one_clause`.
- The API limits the restricted-read compliance path to `SUPERADMIN_COMPLIANCE`, and there is no dedicated compliance database role yet. `audit_logs.reason` is checked for numbers only until SC-271's validation lands.
- `billing_support.wipe_cluster` in the database tests uses `FLUSHALL`. Limit it to its own keys.
- For Terraform: production Redis `maxmemory-policy` must be `noeviction`, and the database `REVOKE ... FROM PUBLIC` must be applied on RDS.

## Blockers
- Memory. About 1 GB is free with no containers running on this 8 GB machine, so heavy CI steps can stop at the 1,024 MB floor (FR-14). Docker takes about 1.7 GB more for the `data` stack.

## Resuming after an interruption
Work in progress is saved in `.claude/worktrees/`. The heavy-step lock is `.claude/heavy.lock`. If its holder has ended, and Docker is idle, remove it. Spike harnesses write to the shared ledger at `engineering/spikes/spend-ledger.csv` on `main`, so commit it after each paid run.
