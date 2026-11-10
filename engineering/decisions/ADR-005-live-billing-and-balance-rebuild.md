# ADR-005: Live billing, settlement and balance rebuild

**Status:** Accepted (Chief Architect). Implementation is tested on a real Redis Cluster before Phase 0 sign-off. Extended by the founder on 2026-11-11 (FR-43, FR-44), built in Milestone 1.
**Governs:** Docs 05 and 10, FR-01, FR-17, FR-18, SC-021 to SC-028.

## Context

During a call, Redis holds the live spendable balance so a pulse can be reserved in about a millisecond. The system of record is the PostgreSQL double-entry ledger. The two are written at different times, and either side can fail. Doc 05's script has four defects: keys in different slots (CROSSSLOT), retries that charge twice, a missing wallet that looks like an empty wallet, and a 60-second lease that loses the record of reserved money when a worker dies.

## Decision

### Truth and definitions

- The ledger is the only system of record. Redis is the live spendable counter. `billing_accounts.wallet_balance_paise` is a reporting copy and never authorizes spending.
- `spendable = ledger balance - open reservations`.
- Billing is per started 30-second pulse with no proration: `billed_pulses = ceil(answered_seconds / 30)`, minimum 1 for an answered call. An unused pulse is one that was reserved and never started.
- All amounts are whole paise. Lua converts only integers, and prepaid balances stay well below 2^53.
- A prepaid pulse is exactly 300 paise (FR-01, SC-267, SC-285). A schema constraint binds the prepaid account to 600 paise per minute. The copy on `call_sessions.pulse_cost_paise`, which the rebuild and the reconciler read, is bound by a trigger, and `arohha_app` has no INSERT or UPDATE right on it. Postpaid contracts keep custom rates. `reserve_pulse.lua` still takes its price from the caller, so a wrong prepaid price stops at settlement: `post_call_settlement` refuses it before money moves.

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

Triggered by `WALLET_NOT_LOADED`, once per tenant under a PostgreSQL advisory lock. While the wallet key is missing every reservation returns `WALLET_NOT_LOADED`, so nothing else can be reserved between the loss and the load.

1. In one repeatable-read snapshot, read the ledger balance, every unsettled call that could have reserved a pulse with its persisted `reserved_pulses` and its `started_at`, and every top-up event not yet applied to Redis.
2. `balance = ledger balance - sum over those calls of (max(reserved_pulses, scheduled_pulses) + 1) x pulse_cost` (SC-266, SC-276). A call counts unless it has no persisted pulses and is in a never-answered status: queued, blocked by compliance, no answer, missed, or refused for funds (SC-284). Such a call cannot have reserved a pulse, so it holds back nothing and cannot empty a wallet as it ages. Every other unsettled call counts, whatever its persisted count, because a finished call may have reserved pulses it never persisted and its debit is not in the ledger yet. The one definition of this set is the migration's `arohha_call_could_have_reserved`, which the rebuild, the true-up and the lost-settlement pass all use. `scheduled_pulses` is the number of pulses the renewal schedule allows for the call's elapsed time: one pulse at call start and renewals at 25 s, 55 s, 85 s and so on, which is `1 + floor((elapsed_seconds + 5) / 30)` in whole-number arithmetic. The result is floored at 0 for prepaid wallets.
3. `load_wallet.lua` sets the balance only if absent, marks those pending top-ups as applied, and sets `wallet:{t}:rebuilt`.
4. Workers that find their lease gone settle through a direct PostgreSQL path using their own counters. No refund reaches Redis in that case.
5. True-up: when a tenant with the rebuilt flag has no open call in Redis, no settlement in flight and no unsettled call that could have reserved a pulse, the reconciler sets the balance to the exact ledger balance and clears the flag. Truing up over such a call would hand back the money the rebuild held for it. A call that cannot have reserved a pulse is not waited for, so a row left in a never-answered status cannot hold a true-up back for ever.

**What the rebuild guarantees.** A call cannot have reserved more pulses than the schedule allows for its elapsed time, however far behind its persistence is, so the rebuilt balance can understate the true spendable balance but cannot overstate it, at any persistence lag. The extra pulse per open call covers a renewal landing right at a schedule boundary, or a timer firing a little early. Workers persist `reserved_pulses` to `call_sessions` asynchronously after each renewal, outside the audio path. The renewal path gains no dependency on PostgreSQL, and nothing in the guarantee depends on how current that persisted copy is.

**Where elapsed time comes from.** `elapsed_seconds` is the database's own clock, `NOW() - started_at`, clamped at zero, so a worker's clock never enters it. `started_at` is `NOT NULL DEFAULT NOW()`, so it cannot be NULL, and `arohha_app` has no INSERT or UPDATE privilege on it, so a worker cannot set it from its own clock. `ended_at` is not used: it is written from the worker's clock, and a call that has ended cannot reserve more. An ended call still unsettled keeps counting from `started_at`, which can only over-subtract until the settler or the reconciler closes it, and the true-up then restores the exact balance. For a queued outbound call `started_at` is the queue time, which over-estimates the same way.

**The guarantee rests on what a worker must do (Wave 1).** First, the worker writes the call row before its first reservation (SC-266). A reservation on a call with no row is invisible to the rebuild. Second, the worker reserves its first pulse only once the call is answered (SC-284), because a never-answered status with no persisted pulses holds back nothing. Third, the worker renews on the schedule. `reserve_pulse.lua` does not enforce the schedule, so a worker that reserves more than one pulse ahead of it can defeat the bound; the extra pulse only covers one renewal landing early. Fourth, the worker passes the account's price to `reserve_pulse.lua`, which takes its price from the caller; a wrong prepaid price is refused only at settlement.

If a settlement stream is lost with entries unread, those calls stay `IN_PROGRESS` in PostgreSQL. The reconciler's lost-settlement pass covers every unsettled call that could have reserved a pulse, including a finished call whose worker never persisted a pulse. It bills from the recorded `ended_at` or the carrier's call record, and it waits 120 seconds from the latest sign of life on the row, so a worker that has just finished can settle first. If neither record exists, or no pulse was persisted, the call is not charged and is flagged in A04, because we never guess a charge. The flag keeps the final status the worker wrote.

**What the exclusion costs (SC-284).** Elapsed time runs from `started_at` with no cap, so a call that could have reserved a pulse and stays unsettled holds back more as it ages, until the settler or the reconciler closes it and the true-up restores the exact ledger. The reconciler closes such a call on its first pass after 120 seconds with no sign of life and no live lease. A never-answered row holds back nothing, however old it is.

**Calls that run out of money mid-call (FR-43, 2026-11-11).** A call that was answered and then ended because the next pulse could not be reserved (FR-17) ends as `ENDED_LOW_BALANCE` and is billed for the pulses it used. It is not a never-answered status, so the rebuild holds it back until it settles. A database guard makes sure a call that reserved any pulse can never be recorded as never answered, which closes the Red-Team's SG4-1: the rebuild trusts a never-answered status, and the runtime role could write one over a call that had reserved. The Milestone 1 billing design defines the guard from evidence the database holds, and its acceptance tests include a call that reserved and persisted nothing, and a persisted count lowered to zero, before the write. `REJECTED_INSUFFICIENT_FUNDS` stays for a call refused before any pulse was reserved.

**Switching an account to prepaid (FR-44, 2026-11-11).** The database refuses to switch an account to prepaid while any of its calls is unsettled, and the switch is retried after they settle. `trg_call_pulse_cost_guard` checks a call's price only when the call row's price is written, so without this an unsettled call priced while the account was postpaid kept its old price after the switch, and the journal then refused its settlement (RT4-17).

### Drift alarm

For every tenant, `drift = redis balance - (ledger balance - open reservations)`. Non-zero drift across two consecutive checks with no settlement or credit in flight raises an alert.

## Rejected alternatives

- **Reservation inside PostgreSQL.** Correct and simple, but a synchronous database write on the call path adds latency and couples calls to database health.
- **Keeping Doc 05's 60-second lease expiry.** Loses money records when a worker dies.
- **A separate wallet service.** Adds a network hop and a failure domain, and Lua on Redis already gives the atomicity.
- **Rebuilding without the extra safety pulse.** A renewal landing right at a schedule boundary, or a timer firing a little early, could overdraft a prepaid wallet, which Doc 13 forbids.
- **The worker persisting to PostgreSQL before asking for the next renewal.** It would make the guarantee true at any lag, but it puts the database on the renewal path and couples calls to database health. The schedule bound gives the same guarantee without it (SC-266).

## Failure modes covered by tests

Retried reservation, 20 and 25 concurrent reservations on one pulse's worth of balance, worker death mid-call, settlement replay, settler crash between commit and acknowledgement, top-up replay, Redis data loss during live calls, rebuild racing a new top-up, a worker's persistence lagging by any number of renewals with a start time the schedule allows, the schedule's exact boundaries at 25 s, 55 s and 85 s, a `started_at` in the future, a finished unsettled call with no persisted pulses with its worker alive and dead, and an old never-answered row that holds back nothing, cannot empty a wallet and does not block the true-up.

## Rollback

The scripts are versioned files loaded at start-up. Rolling back means redeploying the previous version. The ledger is append-only, so a bad settlement is corrected by a reversing entry, not an edit.
