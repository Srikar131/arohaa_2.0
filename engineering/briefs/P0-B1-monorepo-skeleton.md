# P0-B1: Monorepo skeleton, local stack and CI

**Owner:** Role 08 (Senior SRE)
**Read:** Docs 08 and 12; `engineering/spec-corrections.md` (especially SC-096, SC-115 to SC-117, FR-14); `packages/shared-schemas/`; `.env.example`
**May change:** root workspace files (`package.json`, `pnpm-workspace.yaml`, `turbo.json`, `pyproject.toml`, `uv.lock`, lint and type-check config), `.github/workflows/`, `scripts/`, `apps/*/`, `infra/docker/`, `infra/terraform/`, `tests/`, `.env.example`, and `packages/shared-schemas/tools/` plus generated output in `packages/shared-schemas/python/` and `packages/shared-schemas/ts/`.
**May not change:** `packages/shared-schemas/json/`, `packages/shared-schemas/openapi/` (Chief Architect only), `packages/database/migrations/` and `packages/database/redis_lua/` (Role 04), anything in `docs/`.

## Goal

Make this repository root the Doc 12 monorepo (SC-116). One command starts the local stack. One command runs everything CI runs.

## Requirements

**Tooling.** Turborepo with pnpm through corepack (no global installs), with `packageManager` pinned. Node 22. Python 3.12 through a uv workspace. Check the current official docs for each tool and pin exact versions. Turbo runs with concurrency 1, because of the 8 GB limit.

**Apps.** Real and runnable, with no stubs and no placeholder feature pages. Feature code comes in later sprints, and a feature that does not exist yet is simply absent.
- `apps/api-gateway`: FastAPI on Python 3.12. `/healthz` for liveness. `/readyz` checks PostgreSQL and Redis Cluster with 1-second timeouts and reports each result. Settings come from the environment and are validated at start-up. `routes/` exists for later work.
- `apps/voice-orchestrator`: Python 3.12 package. A runnable worker process with health endpoints that checks LiveKit reachability. `pipeline/` exists for later work and `mocks/` exists for P0-B5.
- `apps/customer-web` and `apps/superadmin-web`: Next.js 15, React 19, TypeScript strict, App Router. Each has `/api/health` and one real home page showing the app name, environment and whether the API gateway is reachable, from a real request.

**Contracts tooling.** In `packages/shared-schemas/tools/`:
- Generate Pydantic v2 models and TypeScript types from `json/*.json`. Generated files are committed.
- `schemas.lock.json` holds a SHA-256 of every file in `json/` and `openapi/`. A check fails if a file differs from the lock.
- Tests: every file is valid JSON Schema 2020-12; the OpenAPI file validates as OpenAPI 3.1; the corrected Doc 03 example (build it from Doc 03:53-115 applying SC-060 to SC-068) validates against `fact-graph.v2.json`; the header in Doc 03:125 validates against `control-header.v2.json`; a header with a wrong type or an unknown field fails.
- The contracts are still drafts while you work, so regenerate the lock at the end and say so in your report.

**Memory discipline (FR-14).** This computer is already short of memory: about 0.8 GB free at the time of writing, with paging in use. Before every heavy step (pnpm install, a Next.js build, starting the stack, the full CI run), check free memory with `(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory`. If under 1 GB is free, do not start the step. Wait briefly once and re-check. If it is still under 1 GB, stop and report it to the Chief Architect rather than pushing the machine into swap. Run one heavy step at a time. Keep the Next.js builds out of Docker. Stop the stack as soon as a test is done.

**Local stack** (`infra/docker/docker-compose.local.yml`), with `mem_limit` on every container (FR-14). Target limits: PostgreSQL 256 MB, each Redis node 32 MB, LiveKit server 256 MB, LiveKit SIP 192 MB, API gateway 192 MB, voice worker 256 MB, so the default stack stays under 1.5 GB in total. Raise a limit only if a measured out-of-memory kill forces it, and say so in your report. PostgreSQL 16, a real 6-node Redis 7.2 Cluster with an init job, LiveKit server, LiveKit SIP, API gateway and voice worker. SIP RTP port range limited to what local tests need. Web apps run on the host or under an optional compose profile, so the default stack stays small. Redis Cluster must be usable from clients on the host (for example, with address remapping) as well as inside Docker.

One command: `corepack pnpm stack:up` starts everything and waits for health. `corepack pnpm stack:down` stops it.

**CI.** `.github/workflows/ci.yml` and `scripts/ci_local.py` run the same steps in the same order: lint (ruff, eslint), types (mypy strict, tsc), tests (pytest, vitest), contract lock and generated-code drift check, then the production mock gate (a hook that P0-B5 will fill; until then the step must run and report honestly that no gate exists yet). There is no git remote, so `scripts/ci_local.py` is how CI is proven. It runs each heavy step one at a time.

**Terraform.** `infra/terraform/aws-mumbai-ap-south-1/README.md` only, saying what it will contain and that it arrives in Sprint 4. Never run `terraform apply`.

## Acceptance tests (paste real output in your report)

1. `corepack pnpm stack:up` succeeds from a clean state. `docker stats --no-stream` shows every container under its limit and the total under 1.5 GB.
2. `/readyz` on the API gateway reports PostgreSQL and Redis Cluster healthy. A host client runs a multi-key Lua script with `{tenant}` hash-tagged keys on the cluster.
3. Both web apps build, and `/api/health` responds.
4. `python scripts/ci_local.py` runs all steps and exits 0.
5. Changing one byte in a frozen contract file makes the check fail (show it, then restore).
6. `corepack pnpm stack:down` leaves nothing running.

Commit in small commits with clear messages and no AI attribution. Do not stage or commit `engineering/` paths other than what your brief names, because the Chief Architect is writing there.
