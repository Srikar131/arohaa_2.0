# Design: sip-fallback-responder

**Goal.** A business must not lose calls when our main SIP edge is unreachable (Doc 08 §2).

**Constraints.** Plivo offers one SIP-only Fallback URI, with no phone-number fallback and no documented timeout control (SC-175). No path leaves India (FR-02). Loop guard from Doc 08:30.

**Design.** A very small SIP service in a different availability zone from the main edge. Plivo's Fallback URI points to it. It looks up the tenant from a local copy of the number-to-fallback map, refreshed every few minutes, then bridges the call to `fallback_human_e164`. If the fallback number is the same number that forwarded the call, it plays a pre-cached announcement and queues an alert.

**Rejected alternatives.** Relying on Doc 08's 302 from LiveKit: not possible (SC-158). A second carrier: India numbers cannot be ported in (SC-176).

**Failure modes.** Responder also down: the caller gets the carrier's failure, carried as a known risk. Stale map: at most a few minutes old, and a tenant with no entry gets the announcement.

**Test plan.** Local SIP tests in Sprint 2 (S2-06). Timing measured on real calls, gated. Loop guard tests.

**Rollback.** Remove the Fallback URI, which returns to carrier failure behaviour.
