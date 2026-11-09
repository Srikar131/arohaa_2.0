# ADR-002: Live-call LLM model and caching

**Status:** Proposed by the Chief Architect. The founder confirms, because the choice moves the margin.

**Decision.** Live calls use `gemini-3.5-flash` in `asia-south1`, on-demand, with implicit caching. Explicit caching is added for busy tenants once the cache manager exists (S1-15). The model is a configuration value behind the `llm_streaming` port.

**Why.** Measured in P0-S2 and P0-S3 (`engineering/measurements.md`), with the two models alternating turn by turn:

| | `gemini-3.5-flash-lite` | `gemini-3.5-flash` |
| :--- | ---: | ---: |
| First token P50 / P95 | 811 / 18,157 ms | 609 / 836 ms |
| First token over 2 s | 36 of 103 turns | 0 of 103 turns |
| Verifier blocked | 13.6% of turns | 5.8% of turns |
| Cost of goods, ₹ per minute | 3.02 | 4.24 |
| Margin at ₹6.00 | 50% | 29% |

A caller cannot wait 18 seconds, and every blocked turn sends a caller to a safe script or a human. The ₹1.22 per minute saved does not pay for that.

**Rejected.** `gemini-3.5-flash-lite` for the reasons above. `gemini-2.5-flash`, which returned 404 from `asia-south1` and is past its retirement date (SC-130).

**Consequences.**
- Cost of goods is ₹4.24 per minute at 4 turns per minute, and 29% margin before any GST question (SC-075). Explicit caching brings it to ₹3.16 and 47%, for tenants busy enough to cover the storage.
- The 655 ms target is still not met. Model choice does not close that gap.
- On-demand has a shared quota. One test run had 22 of 104 turns fail with HTTP 429. Production needs either a quota increase or Provisioned Throughput.
- SC-132 stays open. Google has made no written India-processing commitment for on-demand requests, so production use stays blocked until that is settled. Single Zone Provisioned Throughput, the documented route, costs about ₹2,79,600 per month.

**Rollback.** Change the model name in configuration, then repeat the latency and verifier checks for the new model. Nothing else depends on it.
