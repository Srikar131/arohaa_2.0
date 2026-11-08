# ADR-005: Live billing, settlement and balance rebuild

**Status:** Accepted (Chief Architect). Implementation is tested on a real Redis Cluster before Phase 0 sign-off.
**Governs:** Docs 05 and 10, FR-01, FR-17, FR-18, SC-021 to SC-028.

## Context

During a call, Redis holds the live spendable balance so a pulse can be reserved in about a millisecond. The system of record is the PostgreSQL double-entry ledger. The two are written at different times, and either side can fail. Doc 05's script has four defects: keys in different slots (CROSSSLOT), retries that charge twice, a missing wallet that looks like an empty wallet, and a 60-second lease that loses the record of reserved money when a worker dies.

## Decision

### Truth and definitions

- The ledger is the only system of record. Redis is the live spendable counter. `billing_accounts.wallet_balance_paise` is a reporting copy and never authorizes spending.
- `spendable = ledger balance - open reservations`.
- Billing is per started 30-second pulse with no proration: `billed_pulses = ceil(answered_seconds / 30)`, minimum 1 for an answered call. An unused pulse is one that was reserved and never started.
- All amounts are whole paise. Lua converts only integers, and prepaid balances stay well below 2^53.

### Keys (all in the same hash slot per tenant)

`wallet:{t}:bal`, `call:{t}:lease:<call>`, `calls:{t}:open`, `billing:{t}:settlements`, `wallet:{t}:applied:<event>`, `wallet:{t}:rebuilt`. See `packages/shared-schemas/json/redis-keyspace.v1.json`.

### Scripts

| Script | What it does atomically |
| :--- | :--- |
| `reserve_pulse.lua` | Returns `PULSE_ALREADY_RESERVED` if this `(call, pulse_number)` is already held, so a retry never charges twice. Returns `LEASE_SETTLED` if the call has been closed. Returns `WALLET_NOT_LOADED` if the balance key is missing. Returns `INSUFFICIENT_FUNDS` if the mode's limit is not met. Otherwise decrements the wallet, records the pulse in the lease, renews the lease TTL and heartbeat, and adds the call to the open set. |
| `settle_call.lua` | Refunds unstarted pulses to the wallet, marks the lease settled, removes the call from the open set, and appends a `CallSettlement` to the tenant's stream, all at once. Settling twice is a no-op. Billed pulses are capped at reserved pulses. |
| `credit_wallet.lua` | Applies a top-up exactly once per event ID. |
| `load_wallet.lua` | Used only by rebuild. Sets the balance only if absent, and records already-counted credit events in the same step. |

### Call flow (FR-17)

1. Call start: reserve pulse 1. On `INSUFFICIENT_FUNDS`, do not start the LLM or TTS. Bypass to the fallback number, or end the call and alert the owner.
2. Renewals at 25 s, 55 s, 85 s and so on. On failure, tell the LLM to wrap up in one sentence and confirm details on WhatsApp. The call ends at the paid pulse boundary, with up to 5 seconds of unbilled grace so a sentence is not cut off. Arohha absorbs that cost.
3. Call end: `settle_call.lua`, then the settler writes the journal outside the call loop.

### Settler (reliable path outside the call loop)

A consumer group reads each tenant's settlement stream. In one PostgreSQL transaction it inserts the journal entry, protected by a unique constraint on `(reference_type, reference_id)` so duplicates do nothing, and updates `call_sessions` and the reporting balance. It acknowledges the stream entry only after commit. A crash between commit and acknowledgement redelivers, and the unique constraint absorbs it.

### Reconciler (dead workers)

Every 30 seconds it looks for open calls whose heartbeat is older than 45 seconds and settles them from the lease: `answered_seconds` comes from the first reservation and last heartbeat, and billed pulses are capped at reserved pulses. `settled_by` is `RECONCILER`.

### Rebuild if Redis loses a balance

Triggered by `WALLET_NOT_LOADED`, once per tenant under a PostgreSQL advisory lock.

1. In one repeatable-read snapshot, read the ledger balance, every open call with its persisted `reserved_pulses`, and every top-up event not yet applied to Redis.
2. `balance = ledger balance - sum over open calls of (reserved_pulses + 1) x pulse_cost`. The extra pulse per open call covers a renewal not yet persisted, so a rebuild can understate the balance but can never overstate it. The result is floored at 0 for prepaid wallets.
3. `load_wallet.lua` sets the balance only if absent, marks those pending top-ups as applied, and sets `wallet:{t}:rebuilt`.
4. Workers that find their lease gone settle through a direct PostgreSQL path using their own counters. No refund reaches Redis in that case.
5. True-up: when a tenant with the rebuilt flag has no open calls, the reconciler sets the balance to the exact ledger balance and clears the flag.

Workers persist `reserved_pulses` to `call_sessions` asynchronously after each renewal, outside the audio path.

If a settlement stream is lost with entries unread, those calls stay `IN_PROGRESS` in PostgreSQL. The reconciler bills them from the recorded `ended_at` or the carrier's call record. If neither exists the call is not charged and is flagged in A04, because we never guess a charge.

### Drift alarm

For every tenant, `drift = redis balance - (ledger balance - open reservations)`. Non-zero drift across two consecutive checks with no settlement or credit in flight raises an alert.

## Rejected alternatives

- **Reservation inside PostgreSQL.** Correct and simple, but a synchronous database write on the call path adds latency and couples calls to database health.
- **Keeping Doc 05's 60-second lease expiry.** Loses money records when a worker dies.
- **A separate wallet service.** Adds a network hop and a failure domain, and Lua on Redis already gives the atomicity.
- **Rebuilding without the extra safety pulse.** A renewal not yet persisted could overdraft a prepaid wallet, which Doc 13 forbids.

## Failure modes covered by tests

Retried reservation, 20 and 25 concurrent reservations on one pulse's worth of balance, worker death mid-call, settlement replay, settler crash between commit and acknowledgement, top-up replay, Redis data loss during live calls, rebuild racing a new top-up.

## Rollback

The scripts are versioned files loaded at start-up. Rolling back means redeploying the previous version. The ledger is append-only, so a bad settlement is corrected by a reversing entry, not an edit.
