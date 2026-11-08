# Design: api-gateway

**Goal.** One FastAPI control plane for the public API (Doc 07), the web apps, Fact-Graph compilation, vendor webhooks and the outbound compliance gate.

**Constraints.**
- Tenant isolation through PostgreSQL RLS (SC-014). Every request sets `app.current_tenant_id` inside its transaction.
- Identifiers are `<prefix>_<32 hex>` at the edge and UUIDs in the database (SC-006).
- All money in whole paise (FR-01).
- Contract is `packages/shared-schemas/openapi/arohha-v1.yaml`.
- Tenant-supplied URLs refused if private or not HTTPS (SC-090).

**Design.** Stateless FastAPI app on Python 3.12. API keys are stored hashed. Idempotency for `POST /v1/calls` through `idempotency_keys`. Long jobs (ingestion, compile) run as background tasks with status in the database. Outgoing work goes through `outbox_events`, so a crash never loses it or sends it twice without the receiver being able to deduplicate. Errors follow RFC 9457.

**Rejected alternatives.**
- Separate microservices per domain: more failure modes for no benefit at this size.
- ORM-level tenant filters instead of RLS: one missed filter is a cross-tenant leak.
- GraphQL: Doc 07 specifies REST.

**Failure modes.** Database down: read endpoints fail fast with 503, and in-progress calls are unaffected. Vendor webhook replay: idempotency keys. Webhook delivery failures: bounded retries with backoff, then recorded as failed. Compliance gate failure: the call is not dialled (fails closed).

**Test plan.** OpenAPI conformance tests. Cross-tenant tests (P0-B2, P0-B5). Idempotency tests under concurrency. SSRF tests. Mock gate tests (P0-B4).

**Rollback.** Stateless deploy. Migrations are additive within a release, so the previous version keeps working.
