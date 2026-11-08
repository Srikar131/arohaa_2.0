# Status

**Phase:** 0 (authorized by the founder). Sprints 1 to 4 are not authorized.
**Last updated:** 2026-11-08

## Done
- Founder rulings recorded (`engineering/spec-corrections.md` section A). Spec audit and vendor rulings in sections B to E.
- All 6 vendor checks finished and merged (`engineering/vendor-check/`).
- Architecture, service designs, decision records (ADR-001, 003, 004, 005, 006, 009), sprint plan.
- Draft contracts in `packages/shared-schemas/` (freeze comes after the verifier follow-up).
- Founder's keys are in `.env.local` and `.secrets/gcp-vertex.json`. The Supabase containers were stopped with the founder's approval.

## In progress
- P0-B1 monorepo skeleton: code committed on `main`, heavy steps (installs, web builds, local stack, full CI) running.
- P0-S1 verifier: 932 tests pass on its branch. Follow-up in progress: contract rulings SC-220 to SC-225 and cross-checking the number tables against public references.
- P0-S2 Gemini: spend guard, harness and one probe call per model. The full benchmark waits for a quiet machine.

## Blockers
- This computer is short of memory. Heavy steps run one at a time and only with at least 1 GB free.

## Waiting on the founder
- Plivo KYC status. The founder confirmed the India data region and a Hyderabad company registration (SC-170, SC-181).
- The founder has a fluent Telugu and Hindi reviewer. A review sheet of number words and restricted words goes to them once the cross-check is done.

## Next step
1. Finish P0-B1, then P0-B2 database, P0-B3 pulse engine, P0-B4 mock adapters, P0-B5 compliance, in that order.
2. P0-S2 benchmark and P0-S3 latency run on a quiet machine, then P0-S4 and P0-S5 local experiments.
3. Pin the model (ADR-002), write `engineering/measurements.md` and `engineering/cost-model.md`, freeze contracts.
4. Red-Team review, fixes, founder review package. Then stop.
