# ADR-002: Live-call LLM model and caching

**Status:** Decided by the founder on 2026-11-09 (FR-22). It replaces the Chief Architect's earlier proposal of `gemini-3.5-flash` alone.

**Decision.**
- Two tiers are supported through tenant configuration, both in `asia-south1`: `gemini-3.5-flash-lite` and `gemini-3.5-flash` with explicit context caching.
- Routine Surface A SMB calls default to `gemini-3.5-flash-lite` with explicit caching where supported.
- "Where supported" means the prefix meets the 4,096-token minimum and the tenant's volume covers the cache. Otherwise the tenant uses implicit caching.
- The model is a configuration value behind the `llm_streaming` port.

**Cost per minute, measured and published** (`engineering/cost-model.md`):

| Tier | ₹ per minute | Margin at ₹6.00 |
| :--- | ---: | ---: |
| `gemini-3.5-flash-lite`, implicit | 3.02 | 50% |
| `gemini-3.5-flash-lite`, explicit | 2.58 | 57% |
| `gemini-3.5-flash`, explicit | 3.16 | 47% |

**Rejected.** `gemini-2.5-flash`, which returned 404 from `asia-south1` and is past its retirement date (SC-130).

**Known risks, from Phase 0 measurements** (`engineering/measurements.md`):

| | Flash-Lite | Flash |
| :--- | ---: | ---: |
| First token P50 / P95, models alternating turn by turn, implicit cache | 811 / 18,157 ms | 609 / 836 ms |
| First token over 2 s, same run | 36 of 103 turns | 0 of 103 turns |
| Verifier blocked, same run | 13.6% | 5.8% |
| First clause P95, explicit cache, S2 | 2,603 ms | 2,607 ms |

- Neither ruled tier met FR-20's 1,850 ms P95 in S2. Flash with implicit caching did (1,240 ms) but costs ₹4.24 per minute and is outside the ruling. If Wave 1 misses the P95 on the real pipeline, this choice comes back to the founder with those numbers.
- An always-warm explicit cache costs about ₹555 per month per tenant and saves about ₹0.44 per minute on Flash-Lite. It pays for itself at about 1,300 billed minutes per month. A ₹600 starter tenant would lose money on it.
- On-demand has a shared quota. One test run had 22 of 104 turns fail with HTTP 429.
- SC-132 stays open. Google has made no written India-processing commitment for on-demand requests, so production use stays blocked until that is settled. Single Zone Provisioned Throughput, the documented route, costs about ₹2,79,600 per month.

**Rollback.** Change the tenant's model configuration, then repeat the latency and verifier checks for that tier.
