# DOCUMENT 06: TRAI DLT & DPDP Act 2026 Compliance Architecture
**Component:** Outbound Call Classification Router, 140/1600/1601 Header Enforcement, 160-Series Missed Call WhatsApp Bridge, DPDP 7-Year Consent Ledger, PII Redaction Engine  
**Regulatory Frameworks:** TRAI TCCCPR (140 & 1600/1601 Series Directives) + India DPDP Act & Rules (Consent Manager Framework effective Nov 13, 2026)  

---

## 1. Turning Regulatory Compliance into an Enterprise Moat
In 2026–2027, Indian enterprises and SMBs face severe regulatory enforcement:
1. **TRAI Numbering Directives:** Using standard 10-digit mobile numbers or wrong headers for commercial outbound calls triggers immediate SIP trunk disconnection and fines of ₹2 Lakh to ₹10 Lakh.
   * **`140-Series`:** Mandatory for all **Promotional** calls (strictly restricted to 9:00 AM – 9:00 PM IST; scrubbed against National Do Not Call / DND preferences).
   * **`1600/1601-Series`:** Mandatory for **Transactional & Service** calls by BFSI, Regulated Entities, and Commercial Enterprises.
2. **DPDP Act (Digital Personal Data Protection Act):** Requires verifiable, itemized consent records, clear disclosure when processing personal data via automated systems, data localization in India, and right-to-erasure workflows.

---

## 2. Outbound Call Classification & Pre-Dial Compliance Gate

Every outbound call triggered via Surface A (Campaigns), Surface B (Webhooks), or Surface C (`POST /v1/calls`) must pass through the **Sovereign Compliance Gate** before a `SIP INVITE` leaves Arohha's cluster.

```
                   [Outbound Call Request Triggered]
                                  │
                                  ▼
        ┌───────────────────────────────────────────────────┐
        │ 1. INTENT & TEMPLATE CLASSIFIER                   │
        │ Is the call script/prompt Promotional or Service? │
        └───────────┬───────────────────────────┬───────────┘
                    │                           │
        [SERVICE / TRANSACTIONAL]         [PROMOTIONAL / SALES]
      (COD confirm, Appointment, EMI)    (Cold outreach, Upsell, Offer)
                    │                           │
                    ▼                           ▼
        ┌───────────────────────┐   ┌───────────────────────────────────┐
        │ 2A. 1600/1601 ROUTER  │   │ 2B. 140-SERIES & TIME/DND GATE    │
        │ • Verify active link  │   │ • Check IST Time: 09:00 to 21:00  │
        │   (Order ID / Loan ID │   │   (If outside window -> Queue for │
        │   / Explicit Opt-in)  │   │   next morning 09:05 AM IST)      │
        │ • Route via 1601 SIP  │   │ • Scrub against DLT DND Registry  │
        │   Trunk or Verified   │   │   or Verified Explicit Consent    │
        │   Enterprise CLI      │   │ • Route strictly via 140 Trunk    │
        └───────────┬───────────┘   └─────────────────┬─────────────────┘
                    │                                 │
                    └────────────────┬────────────────┘
                                     ▼
        ┌───────────────────────────────────────────────────┐
        │ 3. IN-CALL RUNTIME PROMPT GUARDRAIL               │
        │ If a call is placed on a 1600/1601 Service Trunk, │
        │ the LLM is hard-blocked from pitching promotional │
        │ cross-sells unless initiated by the customer.     │
        └───────────────────────────────────────────────────┘
```

---

## 3. The 160-Series "Unanswered Call" WhatsApp Callback Bridge

### The Telecom Bottleneck
Under TRAI's `1600/1601` numbering architecture, outbound service calls display as `+91 1601 XXX XXX`. However, **telecom networks block customers from dialing back 160-series numbers directly** (or route them to generic IVRs), causing massive drop-offs when a customer misses a call from a bank, clinic, or delivery company.

### Arohha's Automated Bridge Specification
Whenever an outbound `1600/1601` call ends with SIP Release Code `480 (Temporarily Unavailable)`, `486 (Busy Here)`, `408 (Request Timeout / No Answer)`, or call duration $< 4\text{ seconds}$:

1. **Sub-Second Webhook Trigger:** Within $800\text{ ms}$ of SIP termination, the orchestrator triggers the **Missed Call Bridge Worker**.
2. **Meta WhatsApp Utility Card Dispatch:** Sends a pre-approved WhatsApp Utility HSM message to the customer's number:
   > 📞 **Missed Service Call from [Business Name]**  
   > Hello [Customer Name], our automated assistant tried calling you regarding your **[Order #4921 / Appointment at 5:00 PM]**.  
   > *(Note: 1601 service lines cannot receive direct return calls.)*  
   >  
   > Tap below to receive an instant callback right now or confirm via chat:  
   > **[📲 Call Me Back Now]**  **[✅ Confirm on WhatsApp]**
3. **Instant Callback Loop:** When the user taps **[📲 Call Me Back Now]**, Meta fires an interactive button webhook to Arohha, which immediately dials the user back within $3\text{ seconds}$ while the user has their phone in hand—boosting connection rates from 38% to **84%+**.

---

## 4. DPDP Act 2026 Compliance & 7-Year Immutable Consent Ledger

### 4.1 Honest AI Opening Disclosure
Every inbound and outbound conversation starts with a configurable, natural, 2.5-second Honest AI Disclosure in the caller's language:
* **Telugu:** *"Namaskaram, Sri Sai Clinic nundi Arohha AI assistant Meera matladutondi..."*
* **Hindi:** *"Namaste, Sri Sai Clinic ki AI assistant Meera baat kar rahi hoon..."*
* **English:** *"Hello, this is Meera, the AI assistant for Sri Sai Clinic..."*

### 4.2 Automated PII Redaction & Data Residency
* **Data Residency:** 100% of audio recordings, PostgreSQL databases, Redis caches, and LLM inference calls remain strictly pinned inside **AWS Mumbai (`ap-south-1`)** and **GCP Mumbai (`asia-south1`)**.
* **Transcript PII Masking:** Before call transcripts are stored in PostgreSQL or sent to third-party webhooks, a fast regex + NER redaction pass masks Aadhaar numbers, PAN numbers, CVVs, and full card numbers (`XXXX-XXXX-4829`).

### 4.3 Immutable Consent & Audit Schema
```sql
CREATE TABLE dpdp_consent_audit_ledger (
    consent_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    data_principal_phone_hash CHAR(64) NOT NULL, -- SHA-256 of E.164 phone for privacy-preserving lookup
    data_principal_phone_encrypted BYTEA NOT NULL, -- AES-256-GCM encrypted
    
    call_id UUID NOT NULL,
    direction VARCHAR(10) NOT NULL CHECK (direction IN ('INBOUND', 'OUTBOUND')),
    trai_series_used VARCHAR(20) NOT NULL, -- '1601', '140', 'INBOUND_DIVERSION', 'WEBRTC'
    dl_template_id VARCHAR(64),
    
    ai_disclosure_played BOOLEAN NOT NULL DEFAULT TRUE,
    disclosure_timestamp_ms INTEGER NOT NULL,
    consent_purpose VARCHAR(100) NOT NULL, -- e.g., 'APPOINTMENT_BOOKING', 'COD_VERIFICATION'
    consent_artifact_signature CHAR(64) NOT NULL, -- HMAC-SHA256 chaining previous record
    
    retention_expires_at TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '7 years'),
    erasure_requested_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```