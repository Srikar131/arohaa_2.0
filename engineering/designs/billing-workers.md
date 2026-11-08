# Design: billing-settler and billing-reconciler

**Goal.** Turn finished calls into immutable journal entries outside the call loop, settle calls whose workers died, keep Redis and the ledger in agreement.

**Constraints.** ADR-005. Whole paise. The ledger is append-only. A prepaid wallet never goes negative.

**Design.** The settler reads a stream per tenant through a consumer group and writes one journal entry per call in a single transaction, protected by a uniqueness guarantee. It acknowledges only after commit. The reconciler runs every 30 seconds: stale heartbeats, true-up after a rebuild, drift check. Both use the `arohha_platform` database role.

**Rejected alternatives.** Writing the journal from the worker in the call path: couples calls to database health. A cron-only reconciliation with no stream: settlement would be delayed and harder to prove.

**Failure modes.** Settler crash between commit and acknowledgement: redelivery, absorbed by the uniqueness guarantee. Reconciler and worker racing to settle: the Lua script makes the second a no-op. Redis data loss: rebuild per ADR-005. PostgreSQL down: entries wait in the stream.

**Test plan.** P0-B3 acceptance tests 1 to 12.

**Rollback.** Stateless. Bad entries are corrected by reversing entries, never by edits.
