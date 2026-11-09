# ADR-010: Launch scope and unit economics

**Status:** Decided by the founder on 2026-11-09 (FR-23, FR-24, FR-25, FR-30, FR-33) and 2026-11-10 (FR-34, FR-36, FR-39).

**Context.** Phase 0 showed that cost of goods is about twice Doc 05's ₹1.60 per minute or more, that always-on GPUs have no working use at launch, and that clinics, coaching institutes and D2C brands cannot get 1600 or 1601 numbers.

**Decision.**
1. **API-first in India, no GPUs at launch (FR-23).** Vertex `asia-south1` and Sarvam. If the primary India APIs fail, the call goes to the Doc 08 §2 telco PSTN human bypass. This saves ₹3,70,092 per month. It also means Sarvam remains a single point of failure for the AI path.
2. **GST is on top of the price (FR-24).** A ₹600 top-up costs ₹708 and credits 60,000 paise. Billing stays at exactly 300 paise per 30-second pulse. GST is invoiced separately and never touches the wallet balance.
3. **Inbound first (FR-25, FR-30).** Native OS call forwarding and dedicated Plivo DIDs for clinics, coaching centres and SMBs. Unverified SMBs stay inbound only.
4. **Who may use which number series (FR-30).** 1600 for BFSI and Government entities. 1601 for verified Commercial/Service, Utilities and Logistics entities, as TRAI rules permit and Plivo trunk onboarding confirms.
5. **Plivo stays gated until KYC is confirmed (FR-33).** The full Plivo SIP/Zentrunk and webhook adapter is built in Wave 1 and verified by signed webhook and SIP unit tests. Live PSTN dialing stays behind the `MOCK_PROVIDER_NOT_FOR_PROD` gate until the founder explicitly confirms KYC and number provisioning in `.env.local`. It then goes live through a single environment flag.
6. **Numbers on the starter pack (FR-34).** The shared ingress pool (Path A and B) is included at ₹0 per month on the ₹600 pack. A dedicated DID or VMN (Path C) carries a 19,900 paise (₹199) monthly fee or a minimum ₹1,800 top-up, waived in any month with 300 billed minutes or more.
7. **Low-margin alert in A04 (FR-36).** 22% gross margin on implicit-cache tenants and 40% on explicit-cache tenants, measured before explicit-cache storage, which A04 shows separately.

**Unit economics.** The replacement for Doc 05's table is in `engineering/spec-corrections.md`, under the scope notes on FR-20 to FR-27. Cost of goods is 424 paise per minute on the default tier, and 316 and 302 paise on the others, against 600 paise of net revenue.

**Consequences.**
- The default tier's margin is 29%. At 100 minutes on the starter pack, a shared-pool tenant earns ₹176 a month and a dedicated-number tenant earns ₹175.
- The shared pool depends on carrier headers that are unproven (SC-173). A tenant whose carrier strips them cannot use it, pays the ₹199 for a dedicated number, and is told upfront, before being set up (FR-39).
- The payment gateway charges on the ₹7.08 the customer pays. The GST on its fee is recovered as input credit, so the net cost stays ₹0.142 per minute.
- GST invoices must reconcile to the ledger (S3-04 in the sprint plan).
- Doc 01's three outbound playbooks do not ship at launch.
- TRAI has so far opened 1601 only to Utilities and to Logistics and Courier. Commercial/Service entities have no route until it notifies one, so the eligibility check admits only what the rules allow at the time.
- Plivo trunk onboarding does not replace the compliance gate in SC-201 to SC-210. Anything that dials still passes that gate.
- Counting explicit-cache storage, a tenant reaches 40% margin only at about 1,260 billed minutes a month, which is why the alert is measured before storage.

**Rollback.** Each is a configuration or gate setting. GST treatment changes invoice generation only.
