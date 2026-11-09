# Status

**Phase:** 0 (authorized by the founder). Sprints 1 to 4 are not authorized.
**Last updated:** 2026-11-09, 19:30 IST

**Test spending:** ₹860.91 of the ₹2,500 cap (S2 ₹506.32, S3 ₹354.60). No open reservations.

## Done
- Founder rulings and the spec audit (`engineering/spec-corrections.md`).
- All 6 vendor checks (`engineering/vendor-check/`).
- Architecture, service designs, decision records, sprint plan, cost model (`engineering/cost-model.md`).
- P0-B1 monorepo: CI, web builds and contract lock pass. The `data` and `media` partial stacks are proven. The full stack has never started, because the machine rarely has the memory.
- P0-B2 database migration and P0-B3 pulse engine, merged.
- P0-B4 mock adapters and production gate, merged. `packages/database` is in CI.
- P0-B5 Part 1, merged: masked WhatsApp summary, ADR-007 (proposed), compliance design.
- P0-S1 verifier, merged, with the negation fix, language review sheet and lint cleanup. Measured results in `engineering/measurements.md`.
- P0-S2 Gemini benchmark, merged. 1,200 requests, ₹506.32 spent.
- P0-S4 phone routing, merged: router, read-only Plivo lookups, local LiveKit SIP experiments. Real carriers are not tested.
- `recipient_preferences` table (SC-237), merged.
- P0-S3 harness corrections and raw measurement runs, merged. Not finished: see below.

## In progress
| Piece | State | Where |
| :--- | :--- | :--- |
| P0-R1 Red-Team review, Part 1 (no Docker) | Running | Worktree `agent-a71b5073c78102e88`, brief `engineering/briefs/P0-R1-red-team-review.md` |
| Verifier type cleanup | 3,328 tests and lint pass. Strict mypy not run yet: below the 1 GB memory floor. Merge after it passes. | Branch `worktree-agent-a83fdfa9a0a057381`, commit `70b27d3` |
| P0-B5 Part 2: tenant isolation test, consent ledger, erasure proof | Written, uncommitted, not yet proven on the real database. | Worktree `agent-a850daad9a74c89aa` |

## Not started or not finished
- **P0-S3:** the `saaras:v4` run stopped at 86 of 104 turns and needs repeating (run D2). The 8 kHz against 16 kHz Smart Turn check is unfinished. `measurements.md` still says S3 is unmeasured. The model is not pinned in ADR-002.
- **P0-S5:** experiments E-03, E-04, E-05, E-08 and E-09 have never run. The harness is merged.
- **Full stack:** must start once.
- **Red-Team Part 2:** wallet race on real Redis, tenant isolation, erasure proof, full stack, final sign-off.
- **Founder review package:** draft at `engineering/founder-review-package.md`. It needs final numbers and the Red-Team verdict.

## Blockers
- This computer is short of memory. Docker work needs 580 MB (`data`), 772 MB (`media`) or 1 GB (full stack) free, mypy and full test runs need 1 GB, and an S3 measurement needs at least 1 GB on a quiet machine. Free memory at 19:30 was about 700 MB, with Docker off. ChatGPT, Chrome and the Antigravity IDE were using about 2.7 GB between them.

## Waiting on the founder
- Close the memory-heavy apps when the Docker steps are due.
- Plivo KYC status. SC-170 records it as still to be confirmed, while the draft founder package says accepted. India data region and a Hyderabad company registration are confirmed (SC-170, SC-181).
- The language review sheet goes to the founder's Telugu and Hindi reviewer when it is final.
- PROPOSED entries in `engineering/spec-corrections.md`. These go in the founder review package.

## Next step
1. Red-Team Part 1, then assign the fixes it requires.
2. With memory free, one at a time: mypy and merge the verifier cleanup; P0-B5 Part 2 on the `data` stack; P0-S5 on the `media` stack; P0-S3 run D2 and the write-up, then pin the model in ADR-002; the full stack once.
3. Red-Team Part 2 and final sign-off, then finish the founder review package. Then stop and wait for the founder's written approval.

## Resuming after an interruption
Work in progress is saved in `.claude/worktrees/`. The heavy-step lock is `.claude/heavy.lock`. If its holder has ended, and Docker is idle, remove it. Spike harnesses write to the shared ledger at `engineering/spikes/spend-ledger.csv` on `main`, so commit it after each paid run.
