# Status

**Scope:** v1 business-ready platform built end to end: Internal Control Room (`apps/superadmin-web`, port 3001) for global plan voice/model/speed/emotion tuning and tenant governance, plus Business Portal (`apps/customer-web`, port 3000) for business signup/login, Fact-Graph onboarding, AI agents, leads, calls, and billing.
**Last updated:** 2026-11-27. **Test spending:** about ₹874 recorded so far, of ₹2,500 a month outside the GCP credit (FR-45).

## Done
- **Phase 0 & Milestone 1 core (2026-11-11 to 2026-11-22):** Mumbai server (`arohha2`, `asia-south1-c`), real Sarvam ASR/TTS + Vertex Gemini in `asia-south1`, Zero-Guess Verifier + answer templates, two-channel recording, Needs you escalation queue, DPDP consent ledger with wrapped keys, 30s pulse billing + settler + reconciler, and outbound calling through Plivo India ("Call my phone" verified).
- **Phases 1–5 (`b267508`, 2026-11-26):** Adaptive Indic turn detector, voicemail/AMD detector, live call tools, shared caller memory, post-call extraction, multi-carrier LCR trunk manager, Customer Portal, FinOps COGS/PNL/Plans, and CRM/WhatsApp/Razorpay/DLT adapters.
- **v1 End-to-End Flow & Fresh Reset Readiness (2026-11-27):**
  - **Auth & Onboarding:** Added email/password signup & login (`users_rbac.password_hash` via migration 005), `/register` and `/login` in `apps/customer-web`, and `GET /customer/v1/auth/me`.
  - **Global Plan Voice Profiles:** Voice engine (India-only), voices (`te-IN`/`hi-IN`/`en-IN`), speaking speed (`pace` 0.75–1.35), emotion/tone style, LLM model, ASR model, silence window, and barge-in are configured once per commercial plan in Control Room → *Plans & rates* and inherited automatically by every business on that plan. Voice Lab also previews speed (`pace`).
  - **Working Fact-Graph Compiler:** Added `apps/api-gateway/fact_builder.py` so both manual Business Portal forms (`POST /customer/v1/fact-graphs/manual`) and URL ingestion (`POST /customer/v1/fact-graphs/ingest-url`) compile into valid `FactGraphV2` + `compiled-maps.v2` rows usable on live voice calls.
  - **Customer Leads & Superadmin Controls:** Added `/portal/leads` (`GET/POST /customer/v1/leads`), pre-dial wallet balance check in `PhoneCalls.call_lead`, and Control Room → *Tenants* controls to credit test wallet funds and approve KYC / A2P outbound declaration.
  - **No Human Transfer in v1:** Kept `on_transfer` unwired and removed `transfer_to_human` / `request_human_transfer` from all vertical agent presets and portal forms.
  - **Playgrounds, Strict Indic Language Lock, & Self-Serve Telephony (2026-11-27):**
    - Added Control Room **Playground** (`/live`) with standalone zero-DB **Sandbox Playground** + **Tenant & Agent Simulator** (with optional wallet metering & LiveKit/Chat+Audio tabs) and `/fleet` DID pool seeder (`POST /admin/v1/fleet/seed-pool`, migration `009`).
    - Fixed strict language enforcement across `VoiceTextarea`, `AgentStudio` (`STRICT` vs `AUTO` lock), `fact_builder.py`, `tenant_facts.py`, `voice_loop.py` (native Telugu/Devanagari script enforcement), `call_session.py`, and `"visit"` in `_GENERIC_KEY_WORDS`.
    - Added Business Portal **Agent Playground** (`/portal/playground` via `/customer/v1/playground/call|ask`) and **Self-Serve Phone Numbers / DoT Call Forwarding / BYOC SIP** hub (`/portal/numbers` via `/customer/v1/numbers*`) with `assigned_agent_id` routing on DIDs, forwarding, and leads.
  - **Structured Product Makeover & Kingdom Control Room (2026-11-28):**
    - **Starter Credits & Self-Test Phone Calling:** New signups automatically receive configurable starter test credits (`SIGNUP_STARTER_CREDITS_PAISE` = 5000 paise / ₹50, overridable per plan via `features.signup_bonus_paise`). Owners can dial their own mobile (`POST /customer/v1/playground/call-owner`) immediately without waiting for manual KYC approval.
    - **Customer Workspace Restructuring (`apps/customer-web`):** Grouped sidebar (`Home`, `AI Employees`, `Results`, `Calling & Workspace`), sticky bottom Credits meter, 1-screen **Hire an AI Employee** onboarding (`/portal/onboarding` via `POST /customer/v1/onboarding/quick-setup`), scoped 5-tab **AI Employee Workspace** (`/portal/agents/[id]`), Pipeline/List **Leads** CRM, dedicated **Performance** (`/portal/performance`), tabbed **Phone Numbers & KYC** (`/portal/numbers` via `POST /customer/v1/compliance/kyc`), and neutral/semantic `.notice` tones.
    - **Internal Kingdom Control Room (`apps/superadmin-web`):** 4-pillar command navigation, actionable **Command Deck** (`/`) with 1-click KYC/Credit approvals, **Tenant 360° Throne View** (`/tenants/[id]` via `GET /admin/v1/tenants/{id}` — wallet, plan, compliance, DID assign/release, inline AI employee overrides, Fact-Graph, calls, escalations, and ledger), 1-click **Open Workspace as Tenant** impersonation (`/api/tenants/[slug]/impersonate`), and unified **Voice & Agent Lab** tabs.
  - **Clean Reset:** Added `infra/mumbai/reset-test-data.sh --confirm-wipe-test-data` to clear test tenants/calls/leads/recordings while keeping `billing_plans`, `vendor_rate_cards`, `voice_model_registry`, `sip_trunks`, and unassigned DID stock.

## Blocked
- **Inbound phone calls:** Plivo delivers inbound SIP for the number from US addresses (`13.52.9.100`, `18.214.109.141`) while the Mumbai firewall admits only Plivo's India ranges per Founder Decision 2. Outbound calling works via Plivo India. Needs Plivo support to route inbound from India.
- **External webhooks / DND / email:** `api-gateway`, `console`, and `customer-web` bind to `127.0.0.1` only (reached via `scripts/join-call.ps1`). External DLT/DND scrubbing, email alerts, WhatsApp, and Razorpay credentials remain unconfigured for external public launch.

## Next step
Deploy to GCP Mumbai, run `reset-test-data.sh --confirm-wipe-test-data`, configure global voice/model/speed/emotion per plan in Control Room (`http://localhost:3001/plans`), register a fresh business in Business Portal (`http://localhost:3000/register`), and run real-time outbound/browser tests.

## Known issues
- 140 tracked adversarial tests remain in `tests/adversarial/carried_into_milestone_1.txt` (from Phase 0, under FR-41).
- Native Telugu and Hindi review sheet (`engineering/review/telugu-hindi-language-review.md`) awaits founder/native review.
- Real-time latency P50 is ~1.7–1.9 s (target 1.2 s) with occasional Vertex Gemini stalls.
- Pre-launch outbound testing requires `kyc_status = VERIFIED` + an `a2p_declaration_ref` + wallet balance (or credit limit) set in Control Room → *Tenants*, and calling hours are 09:00–21:00 IST.
