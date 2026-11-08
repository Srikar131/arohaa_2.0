# Design: data layer

**Goal.** A system of record that enforces tenancy, immutability and whole-paise money in the database, with fast live state alongside it.

**Constraints.** Docs 05, 06 and 10 as corrected. PostgreSQL 16. Valkey 7.2 or later in production, Redis 7.2 locally (SC-185). S3 and KMS in Mumbai.

**Design.** 31 tables in one migration (SC-011 to SC-013). RLS forced on every tenant-owned table. Triggers make the ledger and consent tables immutable. PII sits behind per-principal keys. Redis holds tenant lookup, balances, leases and streams, keyed per FR-18. S3 layout is in the architecture document.

**Rejected alternatives.** A separate database per tenant: expensive and hard to operate for thousands of small businesses. Application-only enforcement of immutability: one bug or one operator could rewrite financial history.

**Failure modes.** Covered in ADR-005 and the architecture document.

**Test plan.** P0-B2 and P0-B3 acceptance tests, P0-B5 isolation test.

**Rollback.** Forward-only migrations in production, with each release compatible with the previous one.
