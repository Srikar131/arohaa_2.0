# P0-B2: Complete database migration

**Owner:** Role 04 (Senior Backend Engineer)
**Read:** Docs 03, 05, 06, 07, 09, 10; `engineering/spec-corrections.md` in full (it overrides the documents); `engineering/decisions/ADR-005-live-billing-and-balance-rebuild.md`; `packages/shared-schemas/json/`
**May change:** `packages/database/migrations/`, `packages/database/tests/`, `packages/database/README.md`, `packages/database/pyproject.toml`
**Depends on:** P0-B1

## Goal

One complete migration, `packages/database/migrations/001_init_arohha_schema.sql`, on PostgreSQL 16, that implements Doc 10 as corrected, with every rule enforced by the database itself where the corrections say so.

## Tables (31, SC-011)

Doc 10's 14; `api_keys`, `webhook_endpoints`, `webhook_deliveries`, `campaigns`, `campaign_leads`, `integrations`, `whatsapp_messages`, `payments`, `idempotency_keys`, `uploads`, `audit_logs` (SC-012); `data_principal_keys`, `dpdp_erasure_requests`, `loopback_verifications`, `gst_invoices`, `outbox_events`, `mcp_tool_invocations` (SC-013). Design each new table from the feature in the documents that needs it, and give each table a short comment naming the document section it serves. If you believe one is unnecessary or another is missing, report it, because the Chief Architect decides.

## Rules that must hold

- **Roles.** `arohha_owner` owns the schema. `arohha_app` is the tenant-scoped runtime role, with no `BYPASSRLS`, no `SUPERUSER`. `arohha_platform` is for the settler, reconciler, relay and admin plane, with the narrowest grants that work. Local passwords come from environment variables, never the migration.
- **RLS (SC-014).** Every table with a `tenant_id` has RLS enabled and forced, and a policy using `NULLIF(current_setting('app.current_tenant_id', true), '')::uuid`. An unset tenant returns no rows. Tables with nullable `tenant_id` for platform or global rows state precisely who can read those rows. `tenants`, `telecom_number_inventory` and `voice_model_registry` each get an explicit rule, stated in a comment.
- **Immutable tables (SC-015).** Triggers block `UPDATE`, `DELETE` and `TRUNCATE` on `ledger_journal_entries` and `dpdp_consent_audit_ledger`, for every role including the owner.
- **Money.** Every `*_paise` column is `BIGINT`. `CHECK (rate_per_minute_paise % 2 = 0)`, `CHECK (pulse_duration_seconds = 30)` (SC-027), generated `pulse_cost_paise`. `ledger_journal_entries` has a uniqueness guarantee that makes settlement idempotent (ADR-005).
- **No lying defaults (SC-017, SC-018, SC-019).** Quality metrics nullable with no default. `ai_disclosure_played` and `disclosure_timestamp_ms` have no defaults. Carrier and forwarding method nullable.
- **Foreign keys.** No `ON DELETE CASCADE` from `tenants` (SC-020). Foreign keys added per SC-082, SC-105. `caller_e164` is nullable (withheld caller, or erased).
- **Erasure (ADR-007, draft in SC-040).** `data_principal_keys` holds a wrapped per-principal key that can be destroyed. `dpdp_consent_audit_ledger` stores no plaintext PII, uses a keyed `data_principal_phone_hash` (SC-041), and its chain covers no PII. Mutable tables holding PII have a clear erased state.
- **Retention (SC-207).** `retention_expires_at` has no 7-year default. The application sets it by purpose.
- **Fixes:** SC-007, SC-008 (`dl_template_id` nullable, SC-209), SC-009 (usage columns, subpaise definition in a comment), SC-016, SC-080, SC-081, SC-086, SC-087, SC-209 (`a2p_declaration_ref`, and the `A2P_DECLARED_NUMBER` route) and every other correction that touches the schema.
- **Indexes** for the queries the pages need: the ledger by tenant and time, escalations by status, consent by phone hash, calls by tenant and status, outbox pending, webhook deliveries by endpoint.

## Acceptance tests (real PostgreSQL 16 in the local stack; paste output)

1. The migration applies cleanly to an empty database.
2. A test reads the catalog and fails if any table with `tenant_id` lacks RLS enabled, RLS forced, or a policy.
3. A cross-tenant test, enumerating tables from the catalog, inserts rows for tenants A and B and proves `arohha_app` sees only its own rows under `SELECT`, cannot `UPDATE` or `DELETE` the other tenant's rows, and cannot `INSERT` for another tenant. An unset tenant sees zero rows.
4. `UPDATE`, `DELETE` and `TRUNCATE` on both immutable tables fail for every role, including the owner.
5. A catalog test fails if any `*_paise` column is not `BIGINT`, or if any money column is a float type.
6. `rate_per_minute_paise = 601` fails. `pulse_duration_seconds = 60` fails. `pulse_cost_paise` is 300 at the default rate.
7. A new `voice_model_registry` row has NULL quality fields. A new consent row without disclosure values fails.
8. Foreign keys to `tenants` include no cascade (catalog test).

Commit in small commits with clear messages and no AI attribution.
