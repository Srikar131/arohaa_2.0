# Wave 1 Plan

**Status:** replaced, never started. On 2026-11-11 the founder replaced Wave 1 with Milestone 1, defined in `engineering/milestone-1-plan.md` (FR-45). This file is kept as a record. Where the two differ, the Milestone 1 plan applies. Written by the Chief Architect.

## Goal

A full FastAPI backend, a working voice orchestrator worker and an end-to-end local stack start (FR-27). A caller on a local SIP user agent reaches a worker, hears the AI disclosure, gets a verified answer in Telugu, Hindi or English, is billed in whole paise, and leaves a "Needs You" card in the WhatsApp mock when the AI cannot answer. Wave 1 ends with the Red-Team's sign-off report and stops for the founder's written approval.

## Rules for this wave

- At most 2 agents at once, each with its own worktree and non-overlapping paths (FR-19).
- Design first, then contracts, then code. Each task gets one owner and a written brief.
- A fast test subset under 30 seconds on each change. The full verifier and 31-test isolation suites once at the end (FR-26).
- Commit early. Connections on this machine have stalled mid-task.
- Real vendor tests only as smoke checks of 5 to 15 turns, through the shared spend guard (FR-32). No multi-hour audio loops.
- No real phone calls, WhatsApp or payment traffic. Plivo stays behind the gate until the founder confirms KYC and numbers (FR-33).
- Docker takes about 1.7 GB on this machine, and the full stack has a 1 GB free-memory floor. Heavy steps run one at a time under the lock.

## Budget

₹1,639.09 remains of the ₹2,500 cap, which covers Waves 1 to 3 together. Wave 1's limit is ₹600, leaving at least ₹1,039 for Waves 2 and 3. A 15-turn smoke check costs about ₹12.

## Contracts first

Before feature work, the Chief Architect extends and freezes:

| Contract | Change |
| :--- | :--- |
| `openapi/arohha-v1.yaml` | Adds `/numbers`, `/escalations`, `/billing` beyond today's wallet routes, `/admin/*`, and the Plivo SIP and webhook routes. Today it has calls, fact-graphs, tools, webhook endpoints and wallet |
| Verifier per-turn input | From the turn loop: `recent_item_ids` (SC-256), and whether the turn has already answered, whether an earlier clause stated a price, and any open time span (SC-287) |
| Payments | `amount_paise` is net of GST, with gross and GST recorded separately (SC-273) |
| Control header | Stays at v2. The compact format was measured to save only 19 to 40 ms, and any change would need the founder's decision and a new verifier pass |

`designs/voice-orchestrator.md` is updated first for FR-20, FR-21 and FR-29, which replace its 655 ms target and turn detection.

## Work, in order

Task numbers refer to `engineering/sprint-plan.md`. Each stage is at most two agents, one in each lane.

| Stage | Lane A | Lane B |
| :--- | :--- | :--- |
| 1. Foundations | **R04:** gateway foundation (auth, tenant context, RFC 9457 errors, idempotency, outbox relay) and the fact-graph, calls, tools and wallet routes | **R06:** worker on mocks: room lifecycle (S1-11), disclosure and consent row, including a hang-up during disclosure (S1-12, SC-274), header parser and clause chunker (S1-02), verifier before TTS (S1-03), per-turn telemetry (S1-19) |
| 2. Knowledge and turn taking | **R02:** ingestion (S1-13), compiled maps and spellings (S1-14, SC-275), cache manager and tiers (S1-15, FR-28, FR-35), prompt fixes (SC-277), pre-flight generator (S1-16), "Needs You" capture (S1-17) | **R06:** Indic turn detection (S1-08, FR-21, FR-29), filler engine (S1-10, FR-20), barge-in and ducking (S1-09, FR-19) |
| 3. Real vendors and billing | **R04:** pulse engine in the call loop (S3-01), settler and stranded reservations (S3-02, SC-272), numbers, escalations, billing and admin routes, WhatsApp bridge against the mock (S2-08) | **R06 and R03, in turn:** Gemini adapter (S1-01), Sarvam ASR (S1-04), Sarvam TTS (S1-05), Cartesia behind FR-08 (S1-06), Track A normalizer (S1-07) |
| 4. Telecom and compliance | **R07:** Plivo SIP/Zentrunk and webhook adapter, verified by signed webhook and SIP unit tests, single flag to go live (S2-01, FR-33), tenant routing (S2-02), number pool (S2-03), human bypass (S2-06), loopback engine against the mock (S2-04), outbound path gated (S2-07) | **R09 with R04 for migrations:** erasure of the 14 columns (FR-38), post-call worker and PII masking (S2-10), missed-call bridge against the mock (S2-09) |
| 5. Whole system | **R08:** India-only circuit breakers (S2-11), production images, first full stack start | **R06:** end-to-end call on the local stack, latency smoke (S1-20), then a replay of the 33 false blocks with R02 (FR-38) |
| 6. Sign-off | **R10:** independent Red-Team review, a fresh agent | none |

## Carried in from Phase 0

All are in `engineering/STATUS.md` under "Carried into Wave 1". The ones that change a design: the worker writes the call row before its first reservation and renews on schedule (SC-266), the turn loop supplies `recent_item_ids` (SC-256), and the outbox relay treats `pii_erased_at` as "do not send".

## Not in Wave 1

- The 14 web pages (Wave 2). Connectors, chaos drills and the pilot (Wave 3).
- Real PSTN traffic, and the physical SIM matrix (S2-05), until the founder confirms Plivo KYC and approves real calls.
- India fallback evaluation (S2-12): FR-23 launches API-first.
- Terraform and any cloud resource.

## How we will know it is done

1. A local SIP call runs end to end on the full stack: tenant resolved, disclosure played and recorded, verified answer spoken, pulses reserved and settled in whole paise.
2. Every API route conforms to the frozen OpenAPI contract, with tenant isolation on real PostgreSQL.
3. An unanswered question leaves a "Needs You" card in the WhatsApp mock within 2 seconds of call end, measured.
4. FR-20: filler timing, and verified first clause P50 and P95, measured in small smoke runs and reported as they are. A missed target goes to the founder and is not changed by any agent.
5. FR-29: turn-close time and early cuts per language on the E-06 clips, with no vendor calls.
6. FR-19: barge-in flush and ducking measured against 120 ms on the local stack.
7. FR-35: explicit-cache P95 measured, deciding whether the 510-minute switch stands.
8. FR-38: the 14 columns reached by erasure, shown by the column sweep. The 33 false blocks replayed.
9. The full verifier and isolation suites pass (FR-26), and a mock audit lists every stand-in.
10. The Red-Team's sign-off report.

## Risks

- The worker has to run in about 4 GB of Docker on an 8 GB laptop alongside everything else. If the full stack cannot run with real vendors here, the founder is told at once.
- Real-vendor latency on the laptop may miss FR-20. It will be reported, not adjusted.
- The shared pool depends on carrier headers that cannot be proven without real calls (SC-173).
- Sarvam remains a single point of failure until a fallback exists.
