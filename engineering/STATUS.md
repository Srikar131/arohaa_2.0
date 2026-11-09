# Status

**Phase:** 0 (authorized by the founder). Sprints 1 to 4 are not authorized.
**Last updated:** 2026-11-09

## Done
- Founder rulings and the spec audit (`engineering/spec-corrections.md`).
- All 6 vendor checks (`engineering/vendor-check/`).
- Architecture, service designs, decision records, sprint plan.
- P0-B2 database migration and P0-B3 pulse engine, merged. 194 tests pass on real PostgreSQL 16 and real Redis and Valkey clusters.
- P0-B1 monorepo: CI, web builds and contract lock pass. The `data` and `media` partial stacks are proven. The full stack has not started yet, because the machine rarely has the memory.
- P0-S1 verifier merged. Full suite passes. Measured results in `engineering/measurements.md`.
- P0-S2 Gemini benchmark merged. 1,200 requests, ₹506.32 spent.
- P0-B5 Part 1 merged: masked WhatsApp summary, ADR-007 (proposed), compliance design.

## In progress
- P0-S4 phone routing, in its own worktree: router, read-only Plivo lookups, LiveKit SIP experiments.
- P0-S1 follow-up: embedded negation fix, language review sheet, lint cleanup.
- P0-S3 and P0-S5 harnesses, Part 1.
- `recipient_preferences` table (SC-237).

## Blockers
- This computer is short of memory. Docker work needs 580 MB (`data`), 772 MB (`media`) or 1 GB (full stack) free.

## Waiting on the founder
- Plivo KYC status. India data region and a Hyderabad company registration are confirmed (SC-170, SC-181).
- The review sheet goes to the founder's Telugu and Hindi reviewer when it is final.
- PROPOSED entries in `engineering/spec-corrections.md`. These go in the founder review package.

## Next step
1. P0-S3 real measurement on a quiet machine, then pin the model in ADR-002. P0-S5 experiments.
2. P0-B4 mock adapters and production gate. Wire `packages/database` into CI, and fix `.env.example` (`BILLING_DATABASE_URL`).
3. P0-B5 Part 2: tenant isolation test and erasure proof on the real database.
4. Write `engineering/cost-model.md`, freeze contracts, run the full stack once.
5. Red-Team review, fixes, founder review package. Then stop.

## Resuming after an interruption
Work in progress is saved in `.claude/worktrees/`. The heavy-step lock is `.claude/heavy.lock`. If its holder has ended, and Docker is idle, remove it.
