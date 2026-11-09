# ADR-002: Live-call LLM model and caching

**Status:** Decided by the founder on 2026-11-09 (FR-28, which replaces FR-22) and 2026-11-10 (FR-35).

**Decision.** All tiers run in `asia-south1`. The model and cache mode are tenant configuration behind the `llm_streaming` port.

| Tenant | Model and cache | ₹ per minute | Margin at ₹6.00 |
| :--- | :--- | ---: | ---: |
| Surface A SMB, below 510 billed minutes a month (the default) | `gemini-3.5-flash`, implicit | 4.24 | 29% |
| At or above 510 billed minutes a month, once Wave 1 confirms the P95 | `gemini-3.5-flash`, explicit, before cache storage | 3.16 | 47% |
| Selectable per tenant, for cost-sensitive work where P95 latency is relaxed | `gemini-3.5-flash-lite`, implicit | 3.02 | 50% |

A tenant also needs a prefix of at least 4,096 tokens to use explicit caching.

**Why.** In S2, `gemini-3.5-flash` with implicit caching reached the first clause at 1,240 ms P95, inside FR-20's 1,850 ms. Explicit caching took 2.6 s at P95 and costs about ₹555 per month per tenant if kept warm.

**Rejected.** `gemini-2.5-flash`, which returned 404 from `asia-south1` and is past its retirement date (SC-130). `gemini-3.5-flash-lite` as the default, because of the tail below.

**Known risks, from Phase 0 measurements** (`engineering/measurements.md`):

| | Flash-Lite | Flash |
| :--- | ---: | ---: |
| First token P50 / P95, models alternating turn by turn, implicit cache | 811 / 18,157 ms | 609 / 836 ms |
| First token over 2 s, same run | 36 of 103 turns | 0 of 103 turns |
| Verifier blocked, same run | 13.6% | 5.8% |
| First clause P95, explicit cache, S2 | 2,603 ms | 2,607 ms |

- The default tier costs 424 paise per minute. FR-34 removes the ₹24 monthly loss a starter tenant had with a dedicated number.
- The high-volume tier may miss FR-20's P95, going by S2. Wave 1 measures this on the real pipeline.
- The 510-minute switch is Flash's break-even: the saving of about ₹1.08 per minute just covers about ₹555 per month of storage. A tenant's all-in cost is still about ₹4.24 at the switch and reaches ₹3.16 only as volume grows. FR-35 depends on Wave 1 confirming the explicit tier's P95.
- On-demand has a shared quota. One test run had 22 of 104 turns fail with HTTP 429.
- SC-132 stays open. Google has made no written India-processing commitment for on-demand requests, so production use stays blocked until that is settled. Single Zone Provisioned Throughput, the documented route, costs about ₹2,79,600 per month.

**Rollback.** Change the tenant's configuration, then repeat the latency and verifier checks for that tier.
