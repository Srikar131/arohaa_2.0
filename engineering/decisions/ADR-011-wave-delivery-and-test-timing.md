# ADR-011: Wave delivery and test timing

**Status:** Decided by the founder on 2026-11-09 (FR-19, FR-26, FR-27, FR-32) and 2026-11-10 (FR-37, FR-38, FR-40). Wave 1 replaced by Milestone 1 on 2026-11-11 (FR-45).

**Decision.**
- Sprints 1 to 4 are built as three waves: Wave 1 backend API and voice worker, Wave 2 all 14 web pages, Wave 3 connectors, chaos tests and pilot.
- At most 2 agents run at once on this 8 GB machine.
- During a wave, a fast test subset runs on each code change, in under 30 seconds.
- Once at the end of each wave, before Red-Team sign-off, the full verifier suite (54 s today) and the full 31-test PostgreSQL isolation suite (95 s today) run.
- Every wave ends with an independent Red-Team sign-off and stops for the founder's written approval before the next wave.

**Start of Wave 1 (FR-27).** The 31st isolation test and the Red-Team's adjudication of the Phase 0 verifier cases are finished first. Any verifier edge case that needs a fix is fixed first, so that the Red-Team passes 100%. Then work moves straight to Wave 1: the full FastAPI backend, a working voice orchestrator worker and end-to-end local stack startup. Work stops at the end of Wave 1 with the Red-Team sign-off report.

FR-40 replaces the immediate start. Work finishes Phase 0, merges it to `main` once the Red-Team signs off, reports to the founder and stops. Wave 1 starts only on the founder's go-ahead.

**Replaced by Milestone 1 (FR-45, 2026-11-11).** The founder accepted Phase 0 over the re-run's BLOCK (FR-42) and replaced Wave 1 with Milestone 1, defined in `engineering/milestone-1-plan.md`. Where that plan differs from this record on Wave 1, the plan takes precedence. The templates of FR-41 (ADR-012) are built in Milestone 1.

**Test spending (FR-32).** The ₹2,500 cap now covers Phase 0 and Waves 1 to 3 together, with ₹1,639.09 left at the start of Wave 1. Wave 1 may run short real-vendor smoke tests on Vertex `asia-south1`, Sarvam and Cartesia, at 5 to 15 turns per check, recorded in the shared ledger through the existing guard. No multi-hour audio loops.

**Test alignment (FR-37).** Where a Red-Team test fails strictly because it asserts behaviour that FR-20 to FR-33 changed, its expectation is updated to the approved behaviour. The Red-Team applies this case by case, and a test showing a real defect stays failing.

**Wave 1 priorities (FR-38).** The right-to-erasure function wipes or redacts the remaining 14 database columns. The spelling-generation and system-prompt fixes clear the remaining 33 false blocks on true Gemini answers.

**What did not change.** Doc 13's roles and veto, design before code, contracts first, one owner and a written brief per task, separate worktrees for parallel writers, and the limits on real calls, deployment and real personal data.

**Dropped from Phase 0 (FR-19).** The repeat `saaras:v4` latency run and the P0-S5 barge-in experiments. Barge-in is verified in Wave 1, once the voice worker is wired up.

**Consequence.** Doc 08's four-sprint schedule and the task lists in `engineering/sprint-plan.md` still describe the work, grouped differently. The Sprint 1 and Sprint 2 tasks fall in Wave 1, Sprint 3's in Wave 2, and Sprint 4's in Wave 3.

**Rollback.** The founder can return to sprint-by-sprint delivery at any wave boundary.
