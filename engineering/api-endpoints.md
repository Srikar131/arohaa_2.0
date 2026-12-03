# Arohha API endpoints and flows

There are **136 endpoints** across 6 groups: the Business Portal API (`/customer/v1/*`, `:8000`), the Control Room API (`/admin/v1/*`, `:8000`), Public API & webhooks (`:8000`), the Voice Worker (`apps/voice-orchestrator`), the Business Portal Next.js routes (`customer-web`, `:3000`), and the Control Room Next.js routes (`superadmin-web`, `:3001`).

---

## 1. API gateway: Business Portal API, `/customer/v1/*` (58 endpoints)
Every call needs `Bearer <customer session token>`, except where it says **open**. The token is HMAC-signed and carries the tenant ID.

**Auth**
| Endpoint | What it does |
|---|---|
| `POST /auth/register` | **open**: creates a business (tenant + owner with password hash), gives starter credits (₹50) and returns a session token |
| `POST /auth/login` | **open**: checks email and password, returns a session token |
| `POST /auth/google` | **open**: looks up a verified Google identity and returns a token if that user exists |
| `POST /auth/google/link` | links a Google identity to the signed-in user |
| `POST /auth/google/register` | **open**: creates a business from a Google identity (no password) |
| `GET /auth/me` | returns the signed-in user, tenant, plan and role; the portal uses it to check the session |
| `POST /auth/session` | **open**: trades an API key for a session token |

**Dashboard and calls**
| Endpoint | What it does |
|---|---|
| `GET /roi` | ROI and performance numbers for N days (calls, leads, minutes, spend) |
| `GET /calls` | tenant call list, filtered by status and paged |
| `GET /calls/{id}` | one call's details: transcript, turn X-ray, verifier decisions, cost |
| `GET /calls/{id}/recording` | streams the call recording, with range support so the player can seek |

**AI employees (agents)**
| Endpoint | What it does |
|---|---|
| `GET /voices` | Sarvam (`bulbul:v3` & clones), Cartesia and ElevenLabs voices, ambient presets, languages and paces on the tenant's plan |
| `GET /agents` | list of the tenant's AI agents |
| `POST /agents` | creates a custom agent |
| `POST /agents/preset` | creates an agent from an industry preset |
| `GET /agents/{id}` | one agent's configuration |
| `PATCH /agents/{id}` | updates script, voice, language lock, ambient noise, disclosure toggle, tools and status |
| `DELETE /agents/{id}` | deletes or archives an agent |
| `POST /agents/{id}/test-tool` | runs the agent's live HTTP connector once, with the SSRF guard on |
| `POST /onboarding/quick-setup` | "Hire an AI employee" in one step: creates the agent and builds the Fact-Graph from a form, voice pitch or URL |

**Knowledge & Readiness (Golden Business Brain)**
| Endpoint | What it does |
|---|---|
| `GET /knowledge/readiness` | Golden Data Readiness score, required checks and missing fields evaluated before live playground or campaign launch |
| `POST /knowledge/extract` | turns free-form voice/text descriptions (or an optional URL) into structured services, INR prices, hours, policies and offers |
| `GET /fact-graphs` | list of Fact-Graph versions |
| `POST /fact-graphs/manual` | compiles typed prices, active offers/promotions, schedule, policies and address into FactGraphV2 + compiled maps |
| `POST /fact-graphs/ingest-url` | reads the business website (SSRF-safe) and drafts a Fact-Graph |
| `POST /fact-graphs/{id}/activate` | makes a version the live one that calls use |

**Leads and campaigns**
| Endpoint | What it does |
|---|---|
| `GET /leads` | lead & Qualified Lead Sheet rows with AI `outcome`, `qualification_score`, `summary_en`, `next_action` and call direction |
| `POST /leads` | queues one lead for `<30s` dialing after checking wallet, KYC and calling window |
| `GET /campaigns` | campaign list |
| `POST /campaigns` | creates a campaign (agent, calling window, pacing) |
| `GET /campaigns/{id}/leads` | leads in one campaign, enriched with AI qualification extraction fields |
| `POST /campaigns/{id}/leads/bulk` | bulk-uploads leads (paste or CSV) into a campaign |
| `PATCH /campaigns/{id}/status` | starts, pauses or schedules a campaign after enforcing the Golden Data Readiness Gate |

**Testing and playground**
| Endpoint | What it does |
|---|---|
| `POST /voice/preview` | synthesizes sample text via worker `/lab/speak` using Sarvam v2/v3, Cartesia or ElevenLabs with optional ambient background audio |
| `POST /playground/call` | starts a browser test call with an agent; relays to worker `/call/start` after checking readiness |
| `POST /playground/ask` | multi-turn text chat with the agent (`history`, `guardrail_mode`); relays to worker `/lab/ask` |
| `POST /playground/call-owner` | AI rings the owner's mobile via worker `/call/owner` |

**Escalations ("Needs you")**
| Endpoint | What it does |
|---|---|
| `GET /escalations` | questions the AI could not answer safely |
| `POST /escalations/{id}/reply` | owner's answer, which closes the loop (can become a fact or a callback) |

**Phone numbers, KYC, billing**
| Endpoint | What it does |
|---|---|
| `GET /numbers` | owned numbers, available stock, forwarding and BYOC status |
| `POST /numbers/claim` | claims a number from the pool |
| `PATCH /numbers/{id}` | binds a number to an agent (`assigned_agent_id`) |
| `POST /numbers/{id}/release` | gives a number back to the pool |
| `GET /numbers/forwarding-status` | live call-forwarding diagnostics: verification status, assigned agent, carrier info and `INBOUND_DIVERSION` call counts |
| `POST /numbers/forwarding` | sets up call forwarding from the business's existing mobile |
| `POST /numbers/byoc` | registers the business's own SIP trunk or number (bring your own carrier) |
| `POST /compliance/kyc` | submits KYC (legal name, DLT entity) |
| `GET /billing` | wallet balance, ledger and usage |
| `POST /billing/topup-order` | creates a Razorpay order to top up the wallet |

**Developer settings & triggers**
| Endpoint | What it does |
|---|---|
| `GET /integrations` | lists CRM, webhook, Google Sheets, website widget, Meta Lead Ads & IndiaMART connections |
| `POST /integrations` | saves a native CRM or universal speed-to-lead connector (`agent_id`, HMAC secret, default language) |
| `POST /integrations/test-trigger` | dry-run payload normalization check or live `<30s` test dispatch for any speed-to-lead connector |
| `GET /webhooks` | lists outgoing webhook endpoints |
| `POST /webhooks` | adds an outgoing webhook endpoint (signed) |
| `DELETE /webhooks/{id}` | turns a webhook endpoint off |
| `GET /api-keys` | lists API keys |
| `POST /api-keys` | creates an API key, shown once |
| `POST /api-keys/{id}/revoke` | revokes an API key |

## 2. API gateway: Control Room API, `/admin/v1/*` (37 endpoints)
Every call needs `Bearer ADMIN_API_TOKEN`. Only the Control Room's server side holds that token.

| Endpoint | What it does |
|---|---|
| `GET /overview` | Command Deck: calls, revenue, pending KYC and credit requests, health over N hours |
| `GET /logs` | merges gateway logs with the worker's `/logs` for the Live Logs page |
| `GET /tenants` | all businesses |
| `GET /tenants/{id}` | Tenant 360: wallet, plan, KYC, numbers, agents, Fact-Graph, calls, ledger |
| `GET /tenants/{slug}/agents` | agent list for the playground's tenant simulator |
| `POST /tenants/{id}/agents` | operator creates an agent for a tenant |
| `PATCH /tenants/{id}/agents/{agent_id}` | per-agent overrides: language, emotion, pace, barge-in, ambient sound, tools |
| `POST /tenants/{id}/unlock-all` | approves KYC, sets the A2P declaration and 24×7, and credits ₹500 in one click |
| `POST /tenants/{id}/campaigns/launch` | launches a bulk campaign for a tenant |
| `PATCH /tenants/{id}/campaigns/{cid}` | pauses, resumes or reschedules a tenant campaign |
| `POST /tenants/{id}/numbers/assign` | assigns a pool number to a tenant |
| `POST /tenants/{id}/numbers/{nid}/release` | takes a number back from a tenant |
| `POST /tenants/{id}/impersonate` | issues a short-lived customer token so the operator can "open workspace as tenant" |
| `POST /tenants/{id}/credit` | credits the wallet through a ledger entry with an idempotency ID |
| `PATCH /tenants/{id}/compliance` | approves or rejects KYC and the A2P declaration, sets the calling window |
| `GET /calls` | all calls across tenants, filtered |
| `GET /calls/summary` | totals by status |
| `GET /calls/{id}` | full call review: turns, verifier decisions, cost (COGS) |
| `GET /calls/{id}/recording` | streams the recording |
| `GET /escalations` | escalation queue across tenants |
| `POST /escalations/{id}/close` | closes an escalation |
| `POST /escalations/{id}/reply` | operator answers an escalation |
| `GET /leads` | all leads across tenants |
| `POST /leads` | operator queues a lead (for test dialing) |
| `GET /finops/pnl` | profit and loss: revenue against vendor costs |
| `GET /finops/calls` | per-call cost breakdown |
| `GET /finops/alerts` | calls whose margin or cost passed a threshold |
| `GET /finops/rate-cards` | vendor rate cards (Sarvam, Vertex, Plivo, and so on) |
| `POST /finops/rate-cards` | adds a vendor rate card |
| `GET /finops/plans` | commercial plans (`guardrail_mode`, `disclose_ai_identity`, `tts_engine`, `unified_voice`, `ambient_sound`, `use_gemini_live`) |
| `POST /finops/plans` | creates or updates a plan; every tenant on it inherits the voice, guardrail and engine settings |
| `POST /finops/tenants/{id}/plan` | moves a tenant to a plan |
| `GET /fleet/trunks` | SIP trunks (least-cost routing inventory) |
| `POST /fleet/trunks` | adds or updates a SIP trunk |
| `GET /fleet/numbers` | number (DID) inventory |
| `POST /fleet/numbers` | adds or updates a number |
| `POST /fleet/seed-pool` | seeds the number pool |

## 3. API gateway: public API, webhooks and health (7 endpoints)
| Endpoint | What it does |
|---|---|
| `POST /v1/leads` | lead intake for outside systems, authenticated with `Bearer <API key>` (preserves `dynamic_session_facts` & `language_preference`) |
| `POST /v1/crm/{provider}/webhook` | inbound speed-to-lead webhook for 12 sources (`GENERIC_WEBHOOK`, `GOOGLE_SHEETS`, `WEBSITE_WIDGET`, `META_LEAD_ADS`, `INDIAMART`, `SHOPIFY`, `WOOCOMMERCE`, `ZOHO_CRM`, `LEADSQUARED`, `FRESHDESK`, `PRACTO`, `HEALTHPLIX`), forwarding `agent_id` and session facts |
| `POST /v1/webhooks/razorpay` | payment confirmation (signature checked) that credits the wallet |
| `GET /v1/webhooks/whatsapp` | Meta's `hub.verify_token` handshake |
| `POST /v1/webhooks/whatsapp` | inbound WhatsApp messages and statuses (gated, not live) |
| `GET /healthz` | process is up (Docker probe) |
| `GET /readyz` | PostgreSQL and Redis both answer |

## 4. Voice worker (`apps/voice-orchestrator`, 10 endpoints, internal only)
| Endpoint | What it does |
|---|---|
| `POST /livekit/webhook` | LiveKit room and SIP events; resolves inbound DID, BYOC and SIP `Diversion`/`History-Info` (`sip_diversion_router`), flips `forwarding_verified` and starts `CallSession` |
| `POST /call/start` | starts a browser or LiveKit test call with a tenant's agent |
| `POST /call/owner` | outbound Plivo call to the owner's phone |
| `GET /lab/options` | available ASR, TTS engines & voice catalogs (Sarvam `bulbul:v3`/v2/clones, Cartesia, ElevenLabs), ambient presets, LLM & Live models |
| `POST /lab/speak` | text-to-speech synthesis (Sarvam, Cartesia, ElevenLabs) with optional continuous ambient sound mixing and TTFB metrics |
| `POST /lab/ask` | multi-turn conversational text simulation through `CONVERSATIONAL_GROUNDED` / `STRICT_TEMPLATE` and targeted commercial guard |
| `POST /lab/extract-business` | extracts structured Knowledge Brain fields from raw owner pitch text or website content via Vertex Gemini `asia-south1` |
| `GET /healthz` | worker is alive |
| `GET /readyz` | LiveKit is reachable |
| `GET /logs` | the worker's log buffer (the gateway's `/admin/v1/logs` pulls it) |

## 5. Business Portal Next.js routes (`customer-web/app/api`, 14 endpoints)
These sit in front of the gateway: they read the session cookie and pass the token on.

| Endpoint | What it does |
|---|---|
| `GET /api/auth/google` | starts Google OAuth and sets a signed `state` cookie |
| `GET /api/auth/google/callback` | trades the code, then calls gateway `auth/google` to log in, or sends the user to register with a pending cookie |
| `POST /api/auth/impersonate` | receives the operator's form post, checks the token with `auth/me`, sets the session cookie |
| `GET /api/calls/[id]/recording` | passes the recording stream through (range headers kept) |
| `GET /api/export/leads` | downloads Leads & Qualified Lead Sheet rows as CSV (`?filter=all\|qualified\|hot\|callback\|warm\|queued`) |
| `GET /api/export/roi` | downloads the ROI report as CSV |
| `POST /api/knowledge/extract` | relays free-form pitch / website text to gateway `knowledge/extract` |
| `POST /api/integrations/test-trigger` | relays dry-run or live test trigger payloads to gateway `integrations/test-trigger` |
| `POST /api/playground/call` | relays to gateway `playground/call` |
| `POST /api/playground/ask` | relays multi-turn chat to gateway `playground/ask` |
| `POST /api/playground/call-owner` | relays to gateway `playground/call-owner` |
| `POST /api/voice/preview` | relays to gateway `voice/preview` (audio with selected engine, voice and ambient preset) |
| `POST /api/agents/[id]/test-tool` | relays to gateway `agents/{id}/test-tool` |
| `GET /api/health` | portal health |

Login, register and most other mutations are Next.js **server actions** that call the gateway directly through `customerFetch`.

## 6. Control Room Next.js routes (`superadmin-web/app/api`, 10 endpoints)
Middleware requires the console session cookie on everything except `/login` and `/api/health`.

| Endpoint | What it does |
|---|---|
| `POST /api/call/start` | relays to worker `/call/start` |
| `POST /api/call/owner` | relays to worker `/call/owner` |
| `POST /api/lab/speak` | relays to worker `/lab/speak` (Voice Lab) |
| `POST /api/lab/ask` | relays to worker `/lab/ask` (Model Lab & Playground) |
| `GET /api/logs` | relays to gateway `/admin/v1/logs` (Live Logs) |
| `GET /api/calls/[id]/recording` | relays the recording from the gateway |
| `GET /api/tenants/[slug]/agents` | relays to gateway `tenants/{slug}/agents` |
| `POST /api/tenants/[slug]/credit` | turns INR into paise and calls gateway `tenants/{id}/credit` |
| `POST /api/tenants/[slug]/impersonate` | gets a tenant token, then auto-posts it to the portal's `/api/auth/impersonate` |
| `GET /api/health` | console health |

---

## Flows

**Authentication**
- **Business user:** register or login (password or Google) → gateway returns an HMAC session token → the portal stores it in an httpOnly cookie → every server action sends `Bearer token` → `require_customer_session` scopes every query to that tenant ID.
- **Operator:** one password on `/login` (1-second penalty for a wrong guess) → signed console session cookie checked by middleware → server side calls `/admin/v1/*` with `ADMIN_API_TOKEN`.
- **Impersonation:** console → `admin/tenants/{id}/impersonate` → auto-posted to the portal's `/api/auth/impersonate` → verified via `auth/me` → cookie set for that tenant workspace.
- **Machine to machine:** API key → `/v1/leads` or `/customer/v1/auth/session`. Webhooks verify HMAC signatures (Razorpay, CRM providers, Meta).

**Business user journey**
Register (₹50 starter credit) → Voice/Text Business Brain intake or quick-setup → enrich Knowledge tabs (Services & Pricing, Active Offers & Promotions, Timings & Location, Policies) until Golden Data Readiness Gate passes → verify in Voice Preview & Multi-Turn Playground → submit KYC → claim a DID, configure Mobile Call Forwarding (with Live Diagnostics verification) or register BYOC → connect Google Sheets / Website Widget / Meta / IndiaMART / CRM triggers or launch a Bulk Campaign → track Qualified Lead Sheet & export CSV, review transcripts, and resolve "Needs you" escalations.

**Internal operator journey**
Command Deck overview → approve KYC, credit wallets, or use Unlock-all → Tenant 360 (assign numbers, edit agents, launch campaigns) → Plans & Rates (set voice engine, unified voice, ambient noise, disclosure toggle, `guardrail_mode`, Vertex Live toggle) → Voice, Model and Playground Labs → FinOps P&L and margin alerts → Fleet trunks and numbers → Live Logs and call review.

**Call flow, outbound**
- **Instant Speed-to-Lead (`<30s`)**: `/v1/leads`, `/v1/crm/{provider}/webhook`, or portal Quick Add inserts into inbox `campaign_leads` preserving `agent_id`, `language_preference` and `dynamic_session_facts` → `LeadDialer` picks Lane 1 immediately (`is_bulk_campaign=False`) and greets the lead referencing their enquiry.
- **Bulk Campaigning**: CSV/paste upload into a campaign (`is_lead_inbox=False`) launched once Golden Data Readiness Gate passes → `LeadDialer` picks Lane 2 respecting TRAI windows (`TRAI_09_21_IST` / `ANYTIME_24X7`) → AI greets proactively using `campaign_name` outreach context without falsely claiming the prospect enquired.

**Call flow, inbound**
Plivo → LiveKit SIP ingress (CIDRs include Plivo India + Plivo US inbound `13.52.9.0/25`, `18.214.109.128/25`; trunk configures `SIP_ALL_HEADERS` + explicit `Diversion` / `History-Info` attribute mapping) → `/livekit/webhook` → `sip_diversion_router` resolves tenant and assigned receptionist agent → flips `tenants.forwarding_verified = TRUE` automatically on first diverted call → `CallSession` answers → `PostCallProcessor` captures qualified inbound buyers directly into the Lead Sheet (`source='inbound_call'`).

**Voice agent turn** (`call_session.py` → `voice_loop.py`)
1. Optional AI disclosure (respecting plan/agent `disclose_ai_identity` setting); consent record written.
2. Caller audio → `audio_frontend` (16 kHz cleanup) → Sarvam speech-to-text (Mumbai) → `asr_normalizer` (Tenglish/Hinglish & Indian accent repair).
3. `turn_detector` spots end-of-turn and answering machines; `caller_emotion` reads urgency/tone; barge-in lets the caller interrupt.
4. Agent config (`agents/registry.py`) applies `unified_voice` lock (single consistent speaker across multilingual code-switching), `tts_engine` (`sarvam_v3`, `sarvam`, `cartesia`, `elevenlabs`, `sarvam_clone`), `ambient_sound` (`AmbientAudioMixer`), and caller memory (`agents/memory.py`).
5. Vertex Gemini (`asia-south1`, standard streaming or Gemini Live speech-to-speech when enabled) generates warm, persuasive human-like replies; SSRF-guarded live HTTP tools can execute mid-call.
6. **Grounded Guardrail (`CONVERSATIONAL_GROUNDED` vs `STRICT_TEMPLATE`)**: Targeted commercial guard checks numeric prices, discounts/offers, timings and policy guarantees against active Fact-Graph items & active offers while allowing natural conversational engagement, greetings and discovery questions.
7. `prosody_normalizer` → configured TTS engine → `AmbientAudioMixer` adds subtle continuous office/workspace room tone.
8. 30-second pulse billing (300 paise reservation + ledger settlement), dual-channel recording, live logs.

**After the call** (`agents/post_call.py`)
Runs LLM-assisted + deterministic post-call extraction (`outcome`, `qualification_score`, `summary_en`, `next_action`, `sentiment`, `captured_slots`), upserts qualified inbound callers to the Lead Sheet, updates caller memory, writes outbox events for signed webhooks, and reconciles call billing.

---

## Intentional API / M2M-Only Endpoints & Phase 5 Pruning

In **Phase 5**, two dead internal Control Room endpoints with zero callers were removed:
- Deleted `POST /admin/v1/api-keys` (businesses generate API keys themselves via `POST /customer/v1/api-keys`, or operators can impersonate a tenant workspace).
- Deleted unused `GET /api/lab/options` in `superadmin-web/app/api/lab/options/route.ts` and unused `createRateCard` client helper in `superadmin-web/lib/backend.ts` (Control Room pages call `getLabOptions()` directly on the server).

The following 4 gateway endpoints intentionally have no frontend UI caller because they serve external M2M integrations or operator CLI tooling:

| Endpoint | Role |
|---|---|
| `POST /customer/v1/auth/session` | Trades an API key (`exchangeApiKey`) for a short-lived customer JWT for external scripts/integrations. |
| `POST /customer/v1/agents` & `POST /customer/v1/agents/preset` | API-level agent provisioning endpoints (the web portal uses `POST /customer/v1/onboarding/quick-setup`). |
| `POST /admin/v1/finops/rate-cards` | Operator CLI/automation endpoint to activate updated vendor COGS rate cards cleanly without altering Control Room read-only UI. |
