# P0-B5: Tenant isolation proof, consent design and masked WhatsApp summary

**Owner:** Role 09 (Compliance and Security Lead)
**Read:** Docs 06, 09, 10, 13; `engineering/spec-corrections.md` (FR-02, FR-13, SC-014 to SC-018, SC-039 to SC-042, SC-080 to SC-082); `engineering/vendor-check/05-regulatory.md`; the migration in `packages/database/migrations/`; `packages/shared-schemas/json/whatsapp-cards.v1.json`
**May change:** `packages/database/tests/test_tenant_isolation.py`, `apps/api-gateway/compliance/`, `apps/api-gateway/tests/`, `engineering/designs/compliance.md`, `engineering/decisions/ADR-007-erasure-and-consent.md`
**May not change:** the migration. Report what must change to the Chief Architect, who assigns it to Role 04.
**Depends on:** P0-B1, P0-B2, P0-V5

## Goal

Prove tenants are isolated, design erasure so it can coexist with immutable records, and build the one-line masked WhatsApp summary.

## Deliverables

1. **Tenant isolation test.** An independent cross-tenant test written from the threat, not from the migration: run as the real runtime role, attempt to read, change and insert across tenants on every tenant-owned table, including through joins, views, and by setting the tenant setting to invalid values. Doc 13 requires proof for `call_sessions`, `tenant_fact_graphs` and `billing_accounts` at minimum. Yours must cover all of them, enumerated from the catalog.
2. **ADR-007: erasure and consent.** Per-principal encryption key, what erasure destroys, what stays, how the hash chain survives, what remains identifiable after erasure, and the legal questions the Founder must take to a lawyer. Include a working proof on the real database: write a consent chain, erase one principal, show the PII can no longer be decrypted, and show the chain still verifies.
3. **Live tap rules (SC-039).** Consent, disclosure, staff access, reasons, audit and limits for A07, based on P0-V5's reading of current official text.
4. **Masked summary builder** (`apps/api-gateway/compliance/masked_summary.py`, FR-13). Builds the one-line owner summary and the masked caller number. It rejects or strips names, phone numbers, long digit strings, Aadhaar, PAN and card patterns, in English, Telugu and Hindi script. A summary that cannot be made safe is replaced by a generic line, never sent as is. Output always validates against `whatsapp-cards.v1.json`.

## Acceptance tests (paste real output)

1. The isolation test passes, and a deliberately broken policy on a scratch copy makes it fail (show it).
2. The erasure proof runs on the real database and shows both results above.
3. Masked summary: at least 100 adversarial inputs, including mixed-script names and digits written as words, none of which leaks PII.

Commit in small commits with clear messages and no AI attribution.
