# P0-B3: Pulse reservation engine and balance rebuild on Redis Cluster

**Owner:** Role 04 (Senior Backend Engineer)
**Read:** Docs 05 and 10; `engineering/decisions/ADR-005-live-billing-and-balance-rebuild.md`; `engineering/spec-corrections.md` (SC-021 to SC-028, FR-01, FR-17, FR-18); `packages/shared-schemas/json/billing.v1.json` and `redis-keyspace.v1.json`
**May change:** `packages/database/redis_lua/`, `packages/database/billing/` (Python helpers for the settler, reconciler and rebuild), `packages/database/tests/`
**Depends on:** P0-B1, P0-B2

## Goal

Implement ADR-005 exactly, and prove it on a real Redis Cluster and real PostgreSQL.

## Deliverables

- `reserve_pulse.lua`, `settle_call.lua`, `credit_wallet.lua`, `load_wallet.lua` under `packages/database/redis_lua/`.
- Python: settler (consumer group to journal), reconciler (dead workers, true-up, drift check), rebuild. They use the `arohha_platform` database role.

## Acceptance tests (paste real output)

All on the local 6-node Redis Cluster and PostgreSQL 16, with no mocks of either. Production will run on Valkey 7.2 or later (SC-185), so after the suite passes on Redis 7.2, run it again on a local Valkey cluster with the same memory limits, and report both results.

1. **No CROSSSLOT.** All scripts run on the cluster. A negative test shows Doc 05's original key shapes do fail with CROSSSLOT.
2. **Race.** 20 concurrent reservations and, separately, 25 concurrent reservations on a wallet holding exactly 300 paise: exactly 1 succeeds, every other returns `INSUFFICIENT_FUNDS`, and the balance is exactly 0. Repeat 100 times and report any failure.
3. **Retry.** The same `(call, pulse_number)` sent twice charges once.
4. **Full call.** A 48-second call reserves pulse 1 at start, pulse 2 at 25 s. Settle bills 2 pulses, 600 paise, no refund. A call ending at 28 s bills 1 pulse and refunds 300. A call ending at 31 s bills 2.
5. **Low balance mid-call.** With 600 paise, pulses 1 and 2 succeed, pulse 3 returns `INSUFFICIENT_FUNDS`, and the balance never goes below 0.
6. **Worker death.** A lease with a stale heartbeat is settled by the reconciler with `settled_by = RECONCILER`. A late renewal after settlement returns `LEASE_SETTLED`.
7. **Settlement replay.** Delivering the same settlement twice writes one journal entry. Kill the settler between commit and acknowledgement, restart it, and there is still one entry.
8. **Top-up replay.** The same credit event applied twice credits once.
9. **Redis loss.** With live open calls and a pending top-up, wipe the cluster's data. Rebuild, and prove: the rebuilt balance never exceeds the true spendable balance, the pending top-up is not double-counted, workers settle through the direct path, and after open calls finish the true-up makes the Redis balance equal the ledger balance exactly.
10. **Rebuild race.** A top-up committed during a rebuild is counted exactly once.
11. **Latency.** Measure `reserve_pulse.lua` P50 and P95 on the local cluster over at least 10,000 calls, stated as local-only, not production.
12. **Whole paise.** A test reads the scripts and Python billing modules and fails on any float conversion in money handling.

Commit in small commits with clear messages and no AI attribution.
