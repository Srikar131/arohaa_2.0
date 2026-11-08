# ADR-006: Tenant isolation

**Status:** Accepted (Chief Architect).

**Decision.** PostgreSQL row-level security, enabled and forced, on every tenant-owned table. The runtime role `arohha_app` has no bypass. Each request sets `app.current_tenant_id` inside its transaction, and an unset tenant sees no rows (SC-014). Platform jobs use a separate role with narrow grants. Redis keys carry the tenant, and provider caches are per tenant (SC-134). A catalog test fails the build if a table with `tenant_id` lacks a policy.

**Rejected.** One database per tenant: too expensive and hard to run at SMB scale. Application-level filtering alone: one missed filter leaks another business's data.

**Consequences.** Every query runs in a transaction that sets the tenant. Connection pooling must be in transaction mode and use `SET LOCAL`.
