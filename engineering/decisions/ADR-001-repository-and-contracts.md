# ADR-001: Repository layout and contract tooling

**Status:** Accepted (Chief Architect).

**Decision.** This repository root is Doc 12's `arohha-core/` (SC-116). Turborepo with pnpm for TypeScript, uv workspace for Python 3.12. JSON Schema 2020-12 files in `packages/shared-schemas/json/` and an OpenAPI 3.1 file are the source of truth. Pydantic v2 and TypeScript types are generated from them and committed. A lock file of SHA-256 hashes freezes the contracts, and CI fails on any difference.

**Rejected.** Hand-written Pydantic and TypeScript types kept in sync by review, because they drift. Protobuf, because Doc 13 asks for Pydantic and TypeScript, and most interfaces here are JSON already.

**Consequences.** A contract change is a recorded decision, a schema edit by the Chief Architect, regeneration and a new lock.
