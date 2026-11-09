# packages/database

The Arohha data layer: the PostgreSQL schema, the live-billing Lua scripts and the billing workers (Docs 05 and 10, ADR-005, ADR-006).

| Path | What it is |
| :--- | :--- |
| `migrations/001_init_arohha_schema.sql` | The complete PostgreSQL 16 schema: 32 tables (SC-011, plus `recipient_preferences` for SC-202 and SC-210), row-level security, immutable ledgers, grants |
| `redis_lua/` | Atomic billing scripts for Redis Cluster |
| `billing/` | Python helpers: settler, reconciler, rebuild, typed script calls |
| `tests/` | Everything below runs against real PostgreSQL 16 and a real 6-node Redis Cluster |

## Applying the migration

The roles `arohha_owner`, `arohha_app` and `arohha_platform` must already exist. The local stack creates them from `infra/docker/postgres/initdb`, with passwords from the environment and never from this file. Apply as `arohha_owner`, and stop on the first error:

```
psql -v ON_ERROR_STOP=1 -U arohha_owner -d <database> -f migrations/001_init_arohha_schema.sql
```

The whole file is one transaction. Production migrations go forward only.

## Row-level security

Every table with `tenant_id` has RLS enabled and forced. A request must set the tenant inside its transaction, for example `SELECT set_config('app.current_tenant_id', '<uuid>', true)`. Unset or empty means no rows. Connection pooling must be in transaction mode (ADR-006).

| Role | Use | Reach |
| :--- | :--- | :--- |
| `arohha_app` | Tenant-scoped runtime | Only its own tenant's rows, narrow column grants, no access to internal tables (`call_cogs_audit`, `prosody_finetune_dataset`) |
| `arohha_platform` | Settler, reconciler, outbox relay, admin plane | Across tenants, limited by table and column grants. It can delete only expired `idempotency_keys` |
| `arohha_owner` | Runs migrations | Subject to forced RLS like everyone else. No data access, apart from the `api_keys` read behind the `arohha_resolve_api_key` lookup |

`tenants`, `telecom_number_inventory` and `voice_model_registry` each have a rule stated in the migration. Rows with a null `tenant_id` (`users_rbac` staff, platform `audit_logs`) are readable only by `arohha_platform`.

## Money

Whole paise only. Every `*_paise` and `*_subpaise` column is `BIGINT` (1 paisa = 10,000 subpaise). No float appears in the schema or in `billing/`, and `tests/test_billing_whole_paise.py` fails the build if one does.

`ledger_journal_entries` and `dpdp_consent_audit_ledger` refuse `UPDATE`, `DELETE` and `TRUNCATE` for every role, including the owner and the superuser. A correction is a new reversing entry. The one limit is a role that owns a table and issues `ALTER TABLE ... DISABLE TRIGGER`: that takes DDL rights, and those belong only to the migration process.

## Live billing (ADR-005)

The ledger is the system of record. Redis holds the live spendable balance. All keys for one tenant share the `{<tenant>}` hash tag, so every multi-key script runs on one slot.

| Script | Purpose |
| :--- | :--- |
| `reserve_pulse.lua` | Reserves one 30-second pulse, idempotent per `(call, pulse_number)` |
| `settle_call.lua` | Refunds unstarted pulses, closes the lease, appends a `CallSettlement` to the stream |
| `credit_wallet.lua` | Applies a top-up once per event |
| `load_wallet.lua` | Used by rebuild only: sets a balance if absent |
| `heartbeat_lease.lua` | A live worker refreshes its lease |
| `ack_settlement.lua` | Acknowledges and removes a stream entry after commit |
| `true_up_wallet.lua` | Sets a rebuilt wallet to the exact ledger balance |

Python entry points, run from this directory with the `arohha_platform` connection string in `BILLING_DATABASE_URL` and the cluster in `REDIS_CLUSTER_URL` (plus `REDIS_CLUSTER_REMAP_HOST` for a host-run process against the local Docker cluster):

```
python -m billing.settler
python -m billing.reconciler
```

## Running the tests

```
corepack pnpm stack:up data      # from the repository root
uv run --frozen --package arohha-database pytest -m stack -v -s
```

Run from `packages/database`. A worktree does not have the generated credentials file, so point at the main checkout with `AROHHA_STACK_ENV_FILE`. Each run applies the migration to a fresh scratch database and drops it afterwards, so `arohha_local` is not touched. Tests that need a cluster wipe use `FLUSHALL` on the local cluster's primaries only.
