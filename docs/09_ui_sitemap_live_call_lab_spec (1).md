# DOCUMENT 09: Complete UI/UX Sitemap, Live Call Lab, Voice Naturalness R&D Studio & Super-Admin Console Specification
**Component:** Customer Workspace (`app.arohha.ai`), Unified Live Call Testing Lab, Voice Naturalness Fine-Tuning & Release Studio, and Internal SRE/Ops Console (`admin.arohha.ai`)  
**Total Application Footprint:** 14 Core Pages (7 Customer-Facing Pages + 7 Internal Super-Admin & R&D Pages)  
**Completeness Status:** 100% Complete Specification (Zero Placeholders)  

---

## 1. Complete 14-Page Application Sitemap Architecture

To serve a non-technical clinic owner in Hyderabad, a Principal Engineer at a fintech unicorn, and our internal AI Research & Voice QA team, the platform is structured into **7 Customer Workspace Pages** and **7 Internal Super-Admin, R&D & QA Pages**:

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│                        AROHHA FRONTEND ARCHITECTURE (14 PAGES TOTAL)                     │
├──────────────────────────────────────────┬───────────────────────────────────────────────┤
│   PART A: CUSTOMER WORKSPACE (7 Pages)   │  PART B: SUPER-ADMIN, R&D & QA (7 Pages)      │
│             app.arohha.ai                │               admin.arohha.ai                 │
├──────────────────────────────────────────┼───────────────────────────────────────────────┤
│ P01. 5-Minute Onboarding Wizard          │ A01. Global Telemetry & Live Call Matrix      │
│ P02. Command Center & "Needs You" Queue  │ A02. Vendor Circuit Breaker Switchboard       │
│ P03. Canonical Fact-Graph Studio         │ A03. Telecom DID Pool & SIP Trunk Manager     │
│ P04. Live Call Lab & Prosody Tuner ★     │ A04. Unit Economics & COGS Margin Auditor     │
│ P05. Call Ledger, Recordings & Campaigns │ A05. Tenant KYC & TRAI/DPDP Audit Vault       │
│ P06. Numbers, Forwarding & Compliance    │ A06. Voice R&D, Fine-Tuning & Release Gate ★  │
│ P07. Integrations, MCP Tools & Wallet    │ A07. Live Call Tap, Sentiment & QA Console ★  │
└──────────────────────────────────────────┴───────────────────────────────────────────────┘
```

---

## 2. Part A: Customer Workspace Specifications (`app.arohha.ai` — Pages P01 to P07)

### Page P01: 5-Minute Zero-Code Onboarding Wizard (`/onboarding`)
* **Step 1 — Multimodal Business Ingestion:** Drag-and-drop uploader for PDF rate cards, JPEG photos of clinic/shop menus, website URL scraper, or an in-browser 90-second voice recorder where the owner speaks their pricing and timings in Telugu, Hindi, Tamil, Kannada, or English.
* **Step 2 — Canonical Fact-Graph Preview & Persona Selection:** Displays the auto-extracted catalog items (`item_id`, exact price or range), operating hours, boolean policy flags (`parking_available`, `home_visit_available`), and Bargaining Guardrail policy. Includes a dropdown to select a `PRODUCTION_GA` or `CANARY_15` voice persona.
* **Step 3 — Pre-Flight Adversarial Test Call:** Embedded mini WebRTC dialer prompting the owner to try bargaining or asking an unverified question to witness the Zero-Guess Guardrail in action.
* **Step 4 — DoT-Compliant Call Forwarding & Number Setup + ₹600 UPI Starter Pack:**
  * Displays the **3-Tap Native OS Call Forwarding Guide** (Android/iOS Phone Settings $\rightarrow$ Call Forwarding $\rightarrow$ Copy Ingress DID) or **1-Click Dedicated Local DID (`040`/`080`/`022`) assignment**.
  * Embedded Razorpay UPI QR / AutoPay setup (`₹600` = 100 minutes @ `₹6.00/min` / `300 paise` per $30\text{s}$ pulse).

### Page P02: Command Center & "Needs You" Escalation Queue (`/dashboard`)
* **Top KPI Ribbon:** Today's Calls Answered, Autonomous Resolution %, P50 Voice Turn Latency (`ms`), and Live Prepaid Wallet Balance (`₹` + remaining minutes + 1-Click Top-Up button).
* **Center Primary View — The "Needs You" Closed-Loop Escalation Queue:**
  * Displays cards for every call where the caller asked an unverified question (e.g., *"Do you accept Star Health cashless insurance?"*) or requested a special owner exception.
  * Each card shows: Caller Phone, Language Spoken, Call Recording Snippet, Extracted Unverified Question, and **1-Click Owner Action Buttons** (e.g., `[Reply: Yes, Accepted]`, `[Reply: Reimbursement Only]`, `[Custom Reply]`).
  * **Flywheel Toggle:** Checkbox (`[x] Save this answer to my permanent Canonical Fact-Graph`)—when checked, resolving the ticket automatically updates the tenant's `policy_claim_map` or `catalog_and_pricing` and recompiles the Gemini prefix cache.

### Page P03: Canonical Fact-Graph Studio (`/fact-graph`)
* **Visual Structured Editor:** Editable data grid for Catalog Items (`item_id`, Item Name, Synonyms, Price Type `FIXED` vs `RANGE`, Exact/Min/Max Price in INR, Add-on Fees, Inclusions).
* **Boolean & Enum Policy Matrix:** Toggle switches for `parking_available`, `wheelchair_accessible`, `home_visit_available`, `cashless_insurance_accepted`, `credit_or_udhaar_allowed`, and `strict_bargaining_policy` (`ZERO_DISCOUNT` vs `ALLOW_UP_TO_X_PCT`).
* **Compiler & Diff Inspector (Developer Mode):** Displays the compiled `entity_price_map`, `policy_claim_map`, Gemini Prefix Cache status (`WARM_PINNED`), and version history with 1-click rollback.

### Page P04: The Unified Live Call Lab, Flight Simulator & Prosody Tuner (`/call-lab`)
A split-screen engineering and QA workbench where the Left Pane controls the 5 testing modes and the Right Pane renders the **Real-Time Sub-655ms X-Ray Inspector**:

* **Mode 1 (`Mode A: Zero-Cost Browser WebRTC Simulator`):**
  * Connects browser microphone via LiveKit WebRTC directly to the `ap-south-1` Pipecat worker (`₹0.00` PSTN cost).
  * **SIP Header & Context Spoofer:** Input fields to spoof `From` caller number, `Diversion` forwarded business number, and dynamic JSON session facts (`order_id`, `cod_amount_inr`).
  * **Acoustic Noise Injector:** Mixes real-time background audio (`Indian Traffic 85dB`, `Crowded Clinic`, `8kHz Low-Band Cellular Drop`) into the stream to verify Krisp VIVA noise suppression and two-tier barge-in.
* **Mode 2 (`Mode B: Acoustic Prosody, Code-Switch & Naturalness Fine-Tuner`):**
  * **Live Audio Synthesis:** Synthesizes any Tenglish/Hinglish/English utterance in real time and plays the audio stream in the browser.
  * **Prosody Dials:** Speaking Pace ($0.85\times - 1.20\times$), Emotional Warmth & Pitch Contour, Regional Code-Switch Density ($20\% - 90\%$), Backchannel Nodding toggle (`"Avunu"`, `"Haan ji"`), and $8\text{ kHz}$ PSTN Narrowband Filter preview.
  * **Tenant Phoneme & Proper-Noun Lexicon Editor:** Add exact IPA or native script phonetic overrides (`Madhapur` $\rightarrow$ `మాధాపూర్`, `₹2,400` $\rightarrow$ `twenty-four hundred rupees`).
* **Mode 3 (`Mode C: Real PSTN Outbound 140/1601 & Missed-Call WhatsApp Bridge`):**
  * Places a real physical call to a test phone via `1601` (Service) or `140` (Promotional) SIP trunks.
  * Includes a **[Simulate Rejected / Unanswered 1601 Call]** trigger to verify that the Meta WhatsApp Utility callback card arrives within $2.0\text{ seconds}$ with a working `[📲 Call Me Back Now]` webhook button.
* **Mode 4 (`Mode D: Inbound Forwarding & SIP Diversion Loopback Verifier`):**
  * Places an automated loopback test call to the business owner's existing mobile number, instructs them to reject/ignore the call, captures the forwarded SIP `INVITE` on `sip.arohha.ai`, and displays the raw parsed `Diversion` / `History-Info` header and Redis resolution latency (`0.9ms`).
* **Mode 5 (`Mode E: Mid-Call MCP & Webhook Chaos Sandbox`):**
  * Latency injection slider ($0\text{ ms} \rightarrow 3,000\text{ ms}$) and HTTP `500/504` error toggle to verify that the $450\text{ ms}$ acoustic filler phrase fires on time and that failed enterprise APIs gracefully trigger the `"Needs You"` callback flow.
* **Right Pane — Real-Time X-Ray Inspector:**
  * Displays the 6-stage millisecond waterfall bar (`SIP Ingress` + `Krisp/SmartTurn VAD` + `Sarvam ASR` + `Gemini 2.5 Flash TTFT` + `Entity-Tuple AST Verifier` + `Streaming TTS TTFB`), the raw JSON Control Header emitted by the LLM, the live bilingual transcript with per-turn **[🔊 Hear Turn]** buttons, and the real-time COGS vs. `300 paise` pulse ticker.

### Page P05: Call Ledger, Dual-Channel Recordings & Outbound Campaigns (`/calls`)
* **Searchable Call Ledger:** Filter by Inbound/Outbound, Language (`te-IN`, `hi-IN`, `en-IN`), Status (`COMPLETED_RESOLVED`, `ESCALATED_NEEDS_YOU`, `MISSED_1601_WA_SENT`), and Zero-Guess Intercepts.
* **Call Detail Drawer:** Synchronized dual-channel waveform player (Caller on Left Channel, AI on Right Channel), PII-redacted transcript, extracted JSON payload, WhatsApp receipt status, and itemized pulse charge.
* **Outbound Campaign Launcher:** CSV uploader / CRM trigger selector with automated pre-dial TRAI `140` (9 AM–9 PM IST + DND scrub) vs `1601` (Transactional) compliance verification.

### Page P06: Numbers, DoT-Compliant Forwarding & Compliance Hub (`/numbers`)
* **Path 1 — Existing Number Forwarding Setup:** Interactive OS selector (**Android Settings Guide**, **iPhone iOS Settings Guide**, **MyJio / Airtel Thanks Guide**) with 1-click Copy Ingress DID and Loopback Handshake Verifier. (Legacy USSD codes tucked inside an "Advanced / Legacy Feature Phone" accordion with DoT April 2024 advisory notice).
* **Path 2 — Dedicated City DID & 10-Digit VMN Provisioning:** Instant search and 1-click allocation of local landline DIDs (`040`, `080`, `022`, `011`, `044`) or 10-digit Virtual Mobile Numbers (`+91 98XXXXXXXX`).
* **Path 3 — Enterprise BYOT SIP Trunk Configuration:** Displays `sip.arohha.ai` mTLS/SRTP credentials and IP whitelist settings for Surface C customers.

### Page P07: Integrations, MCP Tools & Whole-Paise Billing Wallet (`/settings`)
* **Tab 1 (Native Connectors):** 1-click webhook setup for Shopify, WooCommerce, Zoho CRM, LeadSquared, Freshdesk, and Practo.
* **Tab 2 (Developer API & MCP Tool Registry):** Manage `arohha_live_xxx` keys, register mid-call HTTP/MCP tools with JSON schemas and timeouts, and inspect signed webhook logs.
* **Tab 3 (Double-Entry Wallet & GST Invoices):** Displays live balance in ₹ (`₹6.00/min` = `300 paise` per $30\text{s}$ pulse), UPI AutoPay mandate configuration, double-entry journal table, and monthly GST tax invoice downloads.

---

## 3. Part B: Internal Super-Admin, SRE & Voice R&D Console (`admin.arohha.ai` — Pages A01 to A07)

### Page A01: Global Telemetry & Live Call Matrix (`/admin/telemetry`)
* Real-time cluster dashboard for AWS Mumbai (`ap-south-1`): Active Concurrent Calls, Global P50/P95/P99 Voice-to-Voice Latency gauges, active LiveKit/Pipecat worker pod utilization, and regional GPU pool (`g6e.2xlarge`) VRAM telemetry.

### Page A02: 100% India-Sovereign Vendor Circuit Breaker Switchboard (`/admin/circuit-breakers`)
* Live health status and 1-click manual/auto failover controls for every layer, strictly pinned to Indian regions:
  * **ASR:** `Sarvam Saaras (Primary)` $\leftrightarrow$ `Google Chirp 2 Mumbai (asia-south1)` / `Self-Hosted Whisper-Indic Mumbai (ap-south-1)`.
  * **LLM:** `Gemini 2.5 Flash (Vertex Mumbai asia-south1)` $\leftrightarrow$ `Vertex Delhi (asia-south2)` / `Self-Hosted vLLM Qwen-2.5-32B Mumbai GPU`.
  * **TTS:** `Sarvam Bulbul v4 Flash` $\leftrightarrow$ `Self-Hosted Open-Weight Orpheus-Indic-3B Mumbai GPU`.
  * **Emergency PSTN Bypass Master Toggle:** Forces immediate SIP `302` / bridge to tenant `fallback_human_e164` numbers.

### Page A03: Telecom DID Inventory & SIP Trunk Manager (`/admin/telecom-pool`)
* Manages bulk inventory of Shared Ingress DIDs, Dedicated City DIDs (`040`/`080`/`022`), 10-digit VMNs, and TRAI `1601`/`140` trunks across Exotel, Tata Tele, and Airtel IQ. Tracks channel saturation and quarantine cooldowns.

### Page A04: Unit Economics & Whole-Paise COGS Margin Auditor (`/admin/cogs-audit`)
* Real-time financial waterfall comparing Retail Revenue (`600 paise/min` = `₹6.00/min`) against actual per-call vendor COGS (`~160 paise/min` target across Telco pulses, ASR speech seconds, Gemini cached/uncached tokens, TTS characters, AWS infra, and WhatsApp HSM fees). Flags any tenant whose gross margin drops below $65\%$.

### Page A05: Tenant Governance, KYC & TRAI/DPDP Audit Vault (`/admin/compliance-vault`)
* Approves tenant KYC and DLT Entity IDs, logs blocked attempts to run promotional scripts on `1601` service trunks, verifies the SHA-256 chained 7-year DPDP Consent Ledger, and executes Right-to-Erasure workflows.

### Page A06: Voice Naturalness R&D, Open-Weight LoRA Studio & Release Gatekeeper (`/admin/voice-lab`)
* **Clear Separation of Closed-API vs Open-Weight Models:**
  * **Closed-API Voice Profiles (`Sarvam Bulbul v4`, `Cartesia Sonic-2`):** Tuned via Pre-TTS Phoneme Lexicon overrides, Currency Expanders, and Prosody Markup adapters (`model_training_mode = 'LEXICON_AND_PROSODY_ADAPTER'`).
  * **Self-Hosted Open-Weight Indic TTS Checkpoints (`Orpheus-Indic-3B`, `Indic-Parler-TTS`, `F5-TTS-Indic` on AWS Mumbai `g6e.2xlarge`):** Full **LoRA / DPO weight fine-tuning** on curated 4-second call turns (`model_training_mode = 'OPEN_WEIGHT_LORA'`).
* **5-Axis Blind MOS Benchmark & 4-Stage Release Gatekeeper:**
  * Evaluates Overall MOS, Code-Switch Smoothness, $8\text{ kHz}$ Cellular Intelligibility, TTFB Latency, and Caller Repeat-Ask Rate (`"Huh?"` rate).
  * Controls promotion across `INTERNAL_LAB` $\rightarrow$ `SHADOW_EVAL_5` $\rightarrow$ `CANARY_15` $\rightarrow$ `PRODUCTION_GA` (with 1-click rollback).

### Page A07: Live Call Tap, Sentiment Waveform & Real-Time QA Observatory (`/admin/live-tap`)
* Lists active phone calls across the cluster with live caller sentiment classification (`CALM`, `BARGAIN_OR_URGENT`, `PRONUNCIATION_DRIFT_DETECTED`).
* Allows QA supervisors to **Listen Live (`SILENT_TAP`)**, **Inject a Mid-Call Context Whisper (`PROMPT_WHISPER`)** into the active LLM session, or **Flag a Turn (`FLAG_FOR_FINETUNE`)** to slice the 4-second audio/transcript (with PII masked) directly into the Page A06 dataset queue.