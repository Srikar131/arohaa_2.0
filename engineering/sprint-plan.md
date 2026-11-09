# Sprint Plan

Expands Doc 08 §4 into tasks. Each task has one owner and gets a written brief in `engineering/briefs/` when its sprint is approved. Every sprint ends with Red-Team sign-off, then stops for the founder's written approval.

`[GATE]` marks a task that needs the founder's explicit approval because it spends money, places real calls, sends real WhatsApp or payment traffic, or creates cloud resources.

Roles: R02 AI Engineer, R03 AI Research, R04 Backend, R05 Full-Stack, R06 Voice AI, R07 Telecom, R08 SRE, R09 Compliance, R10 Red-Team, R01 Chief Architect.

## Sprint 1: Core voice pipeline, Fact-Graph and verifier

| ID | Task (document) | Owner | Depends on | Acceptance tests |
| :--- | :--- | :--- | :--- | :--- |
| S1-01 | Real Gemini adapter, `asia-south1` only, retries off, per-tenant prefix (Docs 02, 03; SC-133, SC-135, SC-162) | R02 | Phase 0 | Test fails on any non-Indian hostname. Streams header then speech. A 429 goes to the circuit breaker, never to another region. |
| S1-02 | Control-header stream parser and clause chunker (02 §3.2; SC-036, SC-056) | R06 | S1-01 | Header found within 512 bytes or blocked. Abbreviations and numbers are never split. |
| S1-03 | Verifier integrated before TTS (03 §4) | R02 | P0-S1, S1-02 | Doc 13 attacks 1 and 2 pass end to end. No clause reaches TTS unverified. |
| S1-04 | Sarvam Realtime ASR adapter with partials (02 §3.1; SC-141, SC-142) | R06 | Phase 0 | Partial and final transcripts in te-IN, hi-IN, en-IN, Tenglish and Hinglish on synthetic 8 kHz audio. |
| S1-05 | Sarvam Bulbul TTS adapter, WebSocket pool, transcode to G.711 (02 §1; SC-143) | R03 | Phase 0 | First audio on a warm socket. Reconnect within budget after a drop. |
| S1-06 | Cartesia adapter behind the FR-08 flag | R03 | S1-05 | Unreachable from any live-call path. Tested. |
| S1-07 | Track A normalizer, stages 1 to 3, plus stage 4 on audio (11 §2; SC-111) | R03 | S1-05 | No numeric currency string reaches TTS. Stages 1 to 3 measured against 1.8 ms. |
| S1-08 | Turn detection, Krisp behind its mock until SC-164 is decided (02 §1; SC-165) | R06 | Phase 0 | Accuracy reported per language, including Telugu. P50 and P95 reported. |
| S1-09 | Two-tier barge-in, ducking, truncation (02 §4; SC-160 to SC-163) | R06 | S1-04, S1-05 | Duck under 120 ms, measured. Backchannels do not interrupt. Memory never keeps unheard words. |
| S1-10 | Filler engine with cached clips in every launch language (02 §5) | R06 | S1-05 | Filler at 450 ms, measured. No charge to a vendor per play. |
| S1-11 | Worker attach, one worker per call, room lifecycle (SC-162) | R06 | Phase 0 | One worker per room under concurrency. Crash handling proven. |
| S1-12 | AI disclosure scripts and playout record (06 §4.1; FR-12, SC-018) | R06 | S1-05 | Every call plays disclosure before anything else. Consent row is written from playout. |
| S1-13 | Fact-Graph ingestion: PDF, image, URL, voice note in 8 languages (01 SA-01; SC-138) | R02 | S1-01 | Golden documents compile to valid Fact-Graphs. Handwriting always goes to owner review. |
| S1-14 | Compile `entity_price_map`, `policy_claim_map`, `hours_map`, `item_lexicon` (03 §2; SC-029, SC-034) | R02 | S1-13 | Valid against contracts. Round-trip tests. |
| S1-15 | Prompt compile and cache manager (SC-134) | R02 | S1-14 | Cache per tenant. New version creates a new cache and deletes the old. Below 4,096 tokens is marked ineligible. |
| S1-16 | Pre-flight adversarial generator (01 SA-02) | R02 | S1-15 | 5 scenarios generated and shown for owner approval. |
| S1-17 | "Needs You" capture during calls (FR-16) | R02 | S1-03 | Caller told, number confirmed. Escalation data ready at call end. |
| S1-18 | 500-utterance Indic Golden Suite (11:55; SC-113) | R03 | S1-05 | Suite exists, versioned, covering the launch languages. |
| S1-19 | Turn telemetry for the X-Ray view (09:72; SC-100) | R06 | S1-02 | Every stage in SC-001 measured per turn. |
| S1-20 | Latency run on the integrated pipeline | R06 | S1-01 to S1-19 | Real P50 and P95. Target not lowered. |
| S1-21 | Red-Team review | R10 | all | Sign-off report. |

## Sprint 2: SIP ingress, forwarding verifier and WhatsApp bridge

| ID | Task (document) | Owner | Depends on | Acceptance tests |
| :--- | :--- | :--- | :--- | :--- |
| S2-01 | Plivo trunk integration `[GATE]` (FR-07; SC-170) | R07 | founder confirms region and company | Real inbound call reaches a local-or-India endpoint per SC-170. |
| S2-02 | Tenant routing live: dedicated DID default, shared DID where proven (04 §2; SC-155, SC-173) | R07 | P0-S4, S2-01 | Correct tenant every time. Forged headers refused. Lookup P50 and P95 reported. |
| S2-03 | Number pool, allocation, quarantine (04 §1 Path C; 09 A03; SC-172) | R07 | S2-01 | Allocation is atomic. Only confirmed number types offered. |
| S2-04 | Loopback verification engine `[GATE]` (04:73) | R07 | S2-02 | Detects stripped headers and assigns a dedicated DID. Real call results logged. |
| S2-05 | Physical SIM matrix `[GATE]` (04 §3; SC-042, SC-177, SC-178) | R07 | S2-04 | Every row in Doc 04 §3 logged with evidence. iPhone path as corrected. |
| S2-06 | Human bypass: worker-side transfer and fallback responder (08 §2; SC-158, SC-175) | R07 | S2-01 | Transfer works. Loop guard proven. Timing measured. |
| S2-07 | Outbound dial path (06 §2) | R07 | S2-01 | Dial only after gate approval. Unanswered result codes captured. |
| S2-08 | WhatsApp bridge against the mock: owner card, replies, customer confirmation, Fact-Graph update and recompile (FR-09, FR-13, FR-16) | R04 | Phase 0 | Escalation row and card within 2 seconds, measured. Owner reply updates Fact-Graph when approved. |
| S2-09 | Missed-call bridge against the mock, for eligible outbound service calls (06 §3; FR-13, SC-208) | R09 | S2-07, S2-08 | Card within 800 ms of call end, measured. Callback within 3 seconds, measured on a mock. |
| S2-10 | Post-call worker: redaction, storage, webhook queue (06 §4.2) | R09 | S2-08 | PII masked before storage and webhooks. |
| S2-11 | Vendor circuit breakers, India only (08 §1; SC-131, SC-151) | R08 | S1-01, S1-04, S1-05 | Trips within budget. No path leaves India. Unavailable fallback goes to a human. |
| S2-12 | India fallback candidates evaluated `[GATE]` for any paid GPU or new vendor (SC-148, SC-151) | R03 | S2-11 | Measured verdict for each candidate. |
| S2-13 | Red-Team review | R10 | all | Sign-off report. |

## Sprint 3: Ledger, TRAI and DPDP gate, 14-page UI

| ID | Task (document) | Owner | Depends on | Acceptance tests |
| :--- | :--- | :--- | :--- | :--- |
| S3-01 | Pulse engine in the call loop (05 §3; FR-17) | R06 | P0-B3 | First pulse before LLM. Renewals at 25, 55, 85 s. Wrap-up on failure. Return of unused paise. |
| S3-02 | Settler, reconciler, drift alarm in service (ADR-005) | R04 | P0-B3 | All ADR-005 failure tests pass in the stack. |
| S3-03 | Razorpay top-up and UPI AutoPay against the mock, live `[GATE]` (01:35; 05:88) | R04 | P0-B4 | Webhook replay credits once. Auto-recharge at threshold. |
| S3-04 | Journal views and GST invoices (09 P07; SC-075) | R04 | S3-02, founder decision on GST | Invoices reconcile to the ledger. |
| S3-05 | COGS auditor (05 §2; 09 A04; SC-009) | R04 | S1-19 | Per-call cost from real usage. Flags tenants under the margin line. |
| S3-06 | Web app API contracts | R01 | Phase 0 | Frozen before UI work. |
| S3-07 | Compliance gate (06 §2; SC-201 to SC-204, SC-209, SC-210) | R09 | S2-07 | Series limited by tenant eligibility. No outbound AI call without an A2P declaration. Promotional script blocked on a service line. 10:00 to 21:00 IST and preference bands enforced. Blocked attempts logged. |
| S3-08 | Consent ledger and erasure in service (ADR-007) | R09 | P0-B5 | Chain verifies after erasure. |
| S3-09 | PII redaction: regex and NER in te, hi, en (06 §4.2) | R09 | S2-10 | Adversarial suite passes. |
| S3-10 | Live tap and whisper rules enforced (SC-039, SC-101) | R09 | founder decision | Every action audited. Whisper cannot add facts. |
| S3-11 | P01 onboarding wizard (09; SC-051, SC-177) | R05 | S3-06 | Doc 01's order. USSD hidden. iPhone guide correct. |
| S3-12 | P02 Command Center and "Needs You" queue, with mock WhatsApp inspector (FR-13) | R05 | S2-08 | Card appears immediately and can be answered in the UI. Flywheel toggle works. |
| S3-13 | P03 Fact-Graph Studio (09) | R05 | S1-14 | Editor, compile, diff, rollback. |
| S3-14 | P04 Live Call Lab, 5 modes and X-Ray (09; SC-100) | R05 | S1-19 | Each mode works. Real numbers only. Real-call mode gated. |
| S3-15 | P05 Call Ledger and campaigns (09) | R05 | S3-07 | Search, dual-channel player, CSV campaign through the gate. |
| S3-16 | P06 Numbers and forwarding hub (09; FR-04) | R05 | S2-03 | Guides, DID allocation, BYOT settings. |
| S3-17 | P07 Integrations, tools and wallet (09) | R05 | S3-04 | Keys, tools, webhook logs, journal. |
| S3-18 | A01 Telemetry (09) | R05 | S1-19 | Live measured data. |
| S3-19 | A02 Circuit breaker switchboard (09; SC-131, SC-151) | R05 | S2-11 | Shows only real India options. Audited toggles. |
| S3-20 | A03 Telecom pool (09) | R05 | S2-03 | Inventory, saturation, quarantine. |
| S3-21 | A04 COGS auditor (09) | R05 | S3-05 | Waterfall from real data. |
| S3-22 | A05 Compliance vault (09) | R05 | S3-07, S3-08 | KYC, blocked attempts, chain check, erasure. |
| S3-23 | A06 Voice lab and release gate (09, 11) | R05 | S1-18 | NULL scores fail the gate. Rollback works. |
| S3-24 | A07 Live tap console (09; SC-039) | R05 | S3-10 | Restricted by role and reason. Audited. |
| S3-25 | Red-Team review | R10 | all | Sign-off report. |

## Sprint 4: Surface B and C, chaos drills, pilot

| ID | Task (document) | Owner | Depends on | Acceptance tests |
| :--- | :--- | :--- | :--- | :--- |
| S4-01 | Public REST API from the OpenAPI contract (07; 01 §4) | R04 | Sprint 3 | Conformance tests against the contract. Idempotency proven. |
| S4-02 | Signed webhooks with retries (07 §2; SC-085) | R04 | S4-01 | Replay rejected. At-least-once delivery proven. |
| S4-03 | Mid-call tools and MCP (07 §3; SC-003, SC-089, SC-090) | R04 | S1-03 | Filler at 450 ms, timeout at 1,500 ms. Numbers spoken only from mapped fields. SSRF refused. |
| S4-04 | Connectors: Shopify, WooCommerce, Zoho, LeadSquared, Freshdesk, Practo (01 §3; 09 P07) | R04 | S4-01 | Each passes against the vendor's sandbox, or a tagged mock where none exists. |
| S4-05 | Playbooks: speed-to-lead, COD verification, appointments (01 §3.1) `[GATE]` until a lawyer rules (SC-201) | R04 | S4-04, S3-07 | Each runs through the compliance gate. Real outbound stays off until the founder approves it. |
| S4-06 | WebRTC SDKs: TypeScript, Swift, Kotlin (01:82; SC-050) | R05 | S4-01 | Size measured. Works against the local stack. |
| S4-07 | BYOT SIP (01:79; SC-156) `[GATE]` for real trunks | R07 | S2-02 | Allow-listed trunk works, forged trunk refused. |
| S4-08 | Open-weight LoRA pipeline `[GATE]` for GPUs (11 §3; FR-05, SC-149, SC-152) | R03 | founder decisions | Training on an open-weight model. Never a closed API. |
| S4-09 | MOS harness and 4-stage release gate (11 §4) | R03 | S1-18 | Scores measured. Rollback under 500 ms, measured. |
| S4-10 | Terraform for AWS Mumbai (08 §3), `terraform apply` `[GATE]` | R08 | founder decisions | `terraform validate` passes. Egress rules India only. |
| S4-11 | Observability, self-hosted in India (SC-133) | R08 | S4-10 | No transcript or prompt in logs. |
| S4-12 | Load test (SC-190) | R08 | S4-10 | Calls per node with P50 and P95. |
| S4-13 | Chaos drill: ASR killed mid-call | R08 | S2-11 | Call goes to a human or a proven India fallback. Billing correct. Verified by R10. |
| S4-14 | Chaos drill: wallet reaches ₹0 mid-call | R08 | S3-01 | One-sentence wrap-up, details confirmed on WhatsApp mock, balance exactly 0, never negative. Verified by R10. |
| S4-15 | Chaos drill: full provider failover | R08 | S2-11 | Every vendor down in turn, then all at once. No path leaves India. Calls reach a human. Verified by R10. |
| S4-16 | Chaos drill: forwarding on real SIMs `[GATE]` | R07 | S2-05 | Jio, Airtel, Vi and BSNL results logged, in Hyderabad and Mumbai. Verified by R10. |
| S4-17 | Data residency egress audit (13:106) | R10 | S4-10 | Zero outbound outside India, apart from anything the founder has explicitly excepted. |
| S4-18 | Mock stand-in audit (13:107) | R10 | all | Full list, with nothing hidden. |
| S4-19 | Pilot launch runbook, rollback and release gate `[GATE]` | R08 | all | Reviewed by R10. The release gate builds both production images, one at a time, and passes `scripts/production_mock_gate.py --require-images`. |
| S4-20 | Final Red-Team sign-off | R10 | all | Sign-off report. |

## Coverage check

| Document | Covered by |
| :--- | :--- |
| Doc 01 (onboarding, Surfaces A, B, C, NFRs) | S1-13, S1-16, S2-02 to S2-05, S3-03, S3-11, S4-01 to S4-07, S1-20, S4-12 |
| Doc 02 (latency, ASR, chunking, barge-in, filler) | S1-02, S1-04, S1-08 to S1-10, S1-20 |
| Doc 03 (Fact-Graph, control header, verifier, "Needs You") | S1-03, S1-13 to S1-17, S2-08 |
| Doc 04 (forwarding paths, parser, loopback, SIM matrix) | S2-02 to S2-05, S3-11, S3-16 |
| Doc 05 (pulses, ledger, COGS, GST) | P0-B3, S3-01 to S3-05 |
| Doc 06 (gate, bridge, disclosure, PII, consent) | S1-12, S2-09, S2-10, S3-07 to S3-10 |
| Doc 07 (API, webhooks, tools) | S4-01 to S4-03 |
| Doc 08 (failover, bypass, infrastructure, drills) | S2-06, S2-11, S2-12, S4-10 to S4-16 |
| Doc 09 (14 pages) | S3-11 to S3-24 |
| Doc 10 (database, Redis, S3) | P0-B2, P0-B3, S2-10, S3-02 |
| Doc 11 (Track A, Track B, release gate) | S1-05 to S1-07, S1-18, S3-23, S4-08, S4-09 |
| Doc 12 (monorepo, env, CI/CD) | P0-B1, P0-B4, S4-10, S4-19 |
