# ADR-010: Launch scope and unit economics

**Status:** Decided by the founder on 2026-11-09 (FR-23, FR-24, FR-25).

**Context.** Phase 0 showed that cost of goods is about twice Doc 05's ₹1.60 per minute, that always-on GPUs have no working use at launch, and that clinics, coaching institutes and D2C brands cannot get 1600 or 1601 numbers.

**Decision.**
1. **API-first in India, no GPUs at launch (FR-23).** Vertex `asia-south1` and Sarvam. If the primary India APIs fail, the call goes to the Doc 08 §2 telco PSTN human bypass. This saves ₹3,70,092 per month. It also means Sarvam remains a single point of failure for the AI path.
2. **GST is on top of the price (FR-24).** A ₹600 top-up costs ₹708 and credits 60,000 paise. Billing stays at exactly 300 paise per 30-second pulse. GST is invoiced separately and never touches the wallet balance.
3. **Inbound first (FR-25).** Native OS call forwarding and dedicated Plivo DIDs, for clinics, coaching centres and SMBs. 1600 and 1601 routes are gated strictly to verified BFSI tenants. Non-BFSI outbound is gated behind Plivo trunk verification.

**Unit economics.** The replacement for Doc 05's table is in `engineering/spec-corrections.md`, under the scope notes on FR-20 to FR-27. Cost of goods is 302 to 316 paise per minute against 600 paise of net revenue, a margin of 47% to 50%.

**Consequences.**
- The payment gateway charges on the ₹7.08 the customer pays. The GST on its fee is recovered as input credit, so the net cost stays ₹0.142 per minute.
- GST invoices must reconcile to the ledger (S3-04 in the sprint plan).
- Doc 01's three outbound playbooks do not ship at launch.
- Plivo trunk verification does not replace the compliance gate in SC-201 to SC-210. Anything that dials still passes that gate.
- As ruled, Government entities on 1600 and Utilities or Logistics tenants on 1601 are closed until the founder extends it.
- The 65% margin flag in Doc 09:107 would trip on every tenant until the founder resets it (SC-144).

**Rollback.** Each is a configuration or gate setting. GST treatment changes invoice generation only.
