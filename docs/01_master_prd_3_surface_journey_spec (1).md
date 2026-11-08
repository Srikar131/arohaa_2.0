# DOCUMENT 01: Master PRD & 3-Surface User Journey Specification
**Product:** Arohha — Sovereign Zero-Guess Voice & Conversational Infrastructure  
**Region:** India (`ap-south-1` Mumbai & `asia-south1` Mumbai Strictly Pinned)  
**Target Latency:** $< 655\text{ ms}$ P50 Round-Trip Voice-to-Voice  
**Core Moat:** Entity-Bound Canonical Fact-Graph + Automated TRAI 140/1600/1601 & DPDP 2026 Compliance  

---

## 1. Executive Summary & Architectural Vision
Arohha solves the structural reason 87% of Indian businesses fail to scale Voice AI beyond pilots: **unverified pricing/policy claims, high latency on code-switched Indian languages (Tenglish, Hinglish, Tanglish), complex telecom onboarding, and severe regulatory risk under TRAI DLT and the DPDP Act.**

Instead of building disconnected products for SMBs, mid-market firms, and enterprises, Arohha operates on **one unified core engine** exposed across three integration surfaces:
* **Surface A:** Zero-Code Self-Serve Cloud (SMBs, Clinics, Coaching Institutes, Local Businesses, Solo Professionals)
* **Surface B:** Plug-and-Play Workflow & Webhook Connectors (D2C, E-Commerce, Mid-Market Healthcare, EdTech, Logistics)
* **Surface C:** Programmable Enterprise API, WebRTC SDK & BYOT SIP Trunking (BFSI, NBFCs, Large Enterprises, Tech Platforms)

---

## 2. Surface A: Zero-Code SMB Onboarding & Operations Flow (The 5-Minute Pipeline)

### 2.1 Step-by-Step Onboarding State Machine
```
[1. WhatsApp/OTP Sign-Up] 
       │
       ▼
[2. Multimodal Business Ingestion] (Upload Rate Card/Brochure PDF/Image OR Record 90s Voice Note)
       │
       ▼
[3. Fact-Graph Compilation] (Gemini 2.5 Pro parses & structures item-bound pricing, timings, boolean rules -> JSON Fact-Graph)
       │
       ▼
[4. Pre-Flight Verification & Simulator Call] (Owner speaks to their own AI via WebRTC/Phone to test bargaining & edge cases)
       │
       ▼
[5. Prepaid Wallet Activation] (UPI AutoPay / Instant QR Top-Up: ₹600 starter pack @ ₹6.00/min = 300 paise / 30s pulse)
       │
       ▼
[6. DoT-Compliant Call Forwarding Setup] (Guided Native Android/iOS Call Forwarding Settings + Carrier App Flow + Loopback Verification)
       │
       ▼
[7. LIVE PRODUCTION] (Missed/Busy/All Calls answered; WhatsApp summaries + "Needs You" Queue active)
```

### 2.2 Functional Requirements — Surface A
| Feature ID | Feature Name | Specification & Acceptance Criteria |
| :--- | :--- | :--- |
| **SA-01** | **Multimodal Fact Ingestion** | Must accept PDF brochures, JPEG photos of handwritten registers/menus, website URLs, or spoken voice notes in Telugu, Hindi, Tamil, Kannada, Malayalam, Marathi, Bengali, or English. |
| **SA-02** | **Pre-Flight Stress Test** | Before going live, the system automatically generates 5 adversarial test scenarios (e.g., *"Can you give me a 30% discount if I pay cash?"*, *"Is Root Canal ₹500?"*). Owner must approve the AI's responses. |
| **SA-03** | **DoT-Compliant Zero-Number-Change Setup** | Because DoT restricted USSD star-code call forwarding (`*21*`/`*401*`) in April 2024 and cybercrime advisories flag star-codes, the app defaults to an interactive **3-Tap Native OS Phone Settings Guide** (Android/iOS Supplementary Services $\rightarrow$ Call Forwarding $\rightarrow$ Copy Ingress DID) and Carrier App deep-link, with USSD kept only as an advanced fallback toggle. |
| **SA-04** | **"Needs You" Escalation Queue** | Whenever a caller asks an unverified question not present in the Fact-Graph, the AI logs a structured ticket and sends an interactive WhatsApp message to the owner with a 1-tap voice/text reply button. |
| **SA-05** | **Self-Learning Fact Approval** | When an owner resolves a "Needs You" query (e.g., *"Yes, we have parking for 4 cars"*), the platform asks: *"Save this to your permanent Fact-Graph?"* One tap updates the canonical database. |

---

## 3. Surface B: Mid-Market Workflow Connectors & Event Webhooks

Mid-market businesses run existing CRMs and storefronts. Surface B provides native, zero-code/low-code connectors for **Shopify, WooCommerce, Zoho CRM, LeadSquared, Freshdesk, and Practo/HealthPlix**.

### 3.1 Core Automated Playbooks
1. **Speed-to-Lead Outbound (Real Estate, EdTech, Clinics):**
   * **Trigger:** Lead submits Meta Lead Ad or website form.
   * **Action:** Within $4.0\text{ seconds}$, Arohha dials the lead via a 1601/140-series compliant trunk, qualifies budget/timeline using the Fact-Graph, books a site visit/consultation, and pushes structured tags back to LeadSquared/Zoho.
2. **E-Commerce COD Verification & Address Remediation:**
   * **Trigger:** `orders/create` webhook from Shopify where `payment_gateway == 'COD'` and risk score is medium/high.
   * **Action:** Outbound 1601-series call verifies buyer intent and missing landmark/pincode details in the buyer's local language. Updates Shopify order tags (`COD_CONFIRMED` or `COD_CANCELLED`).
3. **Healthcare Appointment & Pre-Diagnostic Instructions:**
   * **Trigger:** 12 hours prior to scheduled lab test or doctor visit.
   * **Action:** Calls patient in their native language, confirms attendance, communicates verified fasting rules from the Fact-Graph, and dispatches a WhatsApp Utility location pin.

---

## 4. Surface C: Programmable Enterprise API, SDK & BYOT

Designed for large enterprises, fintechs, and developer teams requiring full programmatic control, custom telephony, and zero-trust security.

### 4.1 Four Core Enterprise Primitives
1. **RESTful Call & Fact-Graph Orchestration (`/v1/calls`, `/v1/fact-graphs`):**
   * Pass ephemeral per-call customer context (`customer_name`, `loan_account_no`, `emi_due_amount`, `due_date`) that merges dynamically with the tenant's immutable base Fact-Graph for the duration of that call.
2. **Bring-Your-Own-Telephony (BYOT) SIP Bridge (`sip.arohha.ai`):**
   * Enterprises with existing Tata Tele, Airtel IQ, Exotel, Avaya, or Cisco Unified CM contracts point their SIP trunk directly to Arohha's regional SIP ingress clusters with Mutual TLS (mTLS) and SRTP encryption.
3. **Web & Mobile App Voice SDK (WebRTC):**
   * Lightweight TypeScript, iOS (Swift), and Android (Kotlin) SDKs (<45 KB gzipped) built on LiveKit WebRTC. Enables in-app voice assistants without incurring PSTN telecom charges.
4. **Mid-Call Deterministic Tool Calling & MCP Support:**
   * Allows the voice agent to execute real-time HTTP/MCP actions during the call (`verify_otp`, `reschedule_delivery`, `generate_upi_payment_link`) while enforcing strict JSON schema validation.

---

## 5. Non-Functional Requirements (NFRs) & Service Level Objectives (SLOs)

| Metric | Target SLO | Architectural Enforcement |
| :--- | :--- | :--- |
| **Voice-to-Voice Latency (P50)** | $\le 655\text{ ms}$ | Co-located AWS `ap-south-1` media workers, streaming WebSocket orchestration, Gemini context prefix-caching. |
| **Voice-to-Voice Latency (P95)** | $\le 920\text{ ms}$ | Dynamic filler injection at $450\text{ ms}$ if external enterprise tool calls lag. |
| **Entity-Bound Fact Verification** | $0.00\%$ unverified item-price/boolean claims | Strict JSON control-header emission + post-LLM deterministic `(item_id, price, boolean_policy)` AST verifier before TTS synthesis. |
| **Platform Availability** | $99.95\%$ Uptime | Multi-AZ LiveKit SIP clusters + automatic Telco PSTN bypass to owner's fallback number on cluster failure. |
| **SIP Diversion Lookup** | $\le 2.0\text{ ms}$ | In-memory Redis Cluster mapping `+91XXXXXXXXXX` to pre-compiled tenant Fact-Graph and prompt cache ID. |