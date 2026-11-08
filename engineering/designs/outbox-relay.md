# Design: outbox-relay

**Goal.** Deliver post-call work reliably: tenant webhooks, WhatsApp cards through the mock, and wallet credits.

**Constraints.** FR-09 (no live Meta traffic). FR-13 (masked one-line summary). Doc 07 signature rules (SC-085). The "Needs You" card goes out within 2 seconds after the call (FR-16).

**Design.** Producers write `outbox_events` in the same transaction as the business change. The relay claims due rows with `FOR UPDATE SKIP LOCKED`, delivers, records the attempt, and backs off with a bounded number of retries. WhatsApp goes through the provider interface, and the mock writes to `whatsapp_messages`.

**Rejected alternatives.** Sending directly after commit: a crash loses the message. A message broker: one more system to run for no gain at this size.

**Failure modes.** Relay crash mid-send: redelivered, and receivers deduplicate on `event_id`. Destination down: backoff, then marked failed and visible in P07. Slow destination: per-attempt timeout so it cannot hold up others.

**Test plan.** Crash and replay tests. 2-second card timing measured. Signature tests. A test that no socket opens to Meta.

**Rollback.** Stateless. Pending rows wait for the previous version.
