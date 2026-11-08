# DOCUMENT 04: Telecom Provisioning, SIP Diversion & DoT-Compliant Call Forwarding Architecture
**Component:** Multi-Telco SIP Ingress, RFC 5806 Diversion Routing, DoT-Compliant Native Call Forwarding Onboarding, DID/VMN Pool Manager  
**Supported Indian Carriers:** Reliance Jio, Bharti Airtel, Vodafone Idea (Vi), BSNL  
**Target Tenant Resolution Time:** $\le 1.2\text{ ms}$ via Redis Cluster  

---

## 1. Regulatory Reality: DoT USSD Restriction (April 2024) & Carrier-Safe Onboarding
On **15 April 2024**, India's Department of Telecommunications (DoT) suspended USSD-based unconditional call forwarding (`*401*`, `*21*`) across Indian mobile networks to curb SIM-swap and OTP forwarding fraud, and Indian cybercrime advisories actively warn citizens against dialing `*21*` or `*401*` strings.

Therefore, **Arohha does NOT rely on USSD star-codes as its primary onboarding mechanism.** Instead, Arohha implements a **3-Path DoT-Compliant Call Setup Architecture** that works reliably across 100% of Jio, Airtel, Vi, and BSNL SIMs without triggering scam warnings:

### Path A (Primary for Existing Mobile Numbers): 3-Tap Native OS Call Forwarding Settings
Standard GSM/IMS Supplementary Services configured through the phone's built-in **Android / iOS Phone Settings menu** (which uses the carrier's authenticated IMS/VoLTE `Ut` interface over XCAP rather than legacy USSD) remain 100% legal, carrier-supported, and active across Jio, Airtel, and Vi:
1. During Step 6 of Onboarding, Arohha detects whether the business owner is on **Android (Samsung OneUI / Xiaomi HyperOS / Stock Google Dialer)** or **iOS (iPhone)** and displays a 15-second visual walkthrough:
   * **iOS:** `Settings` $\rightarrow$ `Apps` $\rightarrow$ `Phone` $\rightarrow$ `Call Forwarding` $\rightarrow$ Paste Arohha Ingress DID (`+91 40 4736 2900`).
   * **Android:** `Phone Dialer` $\rightarrow$ `Settings` $\rightarrow$ `Calls / Supplementary Services` $\rightarrow$ `Call Forwarding` $\rightarrow$ Choose **`Forward When Busy`** or **`Forward When Unanswered`** $\rightarrow$ Paste Arohha Ingress DID.
2. A single **[📋 Copy Arohha Forwarding Number]** button copies the exact regional ingress DID to the clipboard, followed by the **Automated Loopback Verification Call**.

### Path B (Carrier App Assisted): MyJio & Airtel Thanks Call Manager
For owners who manage their business SIM inside the **MyJio** or **Airtel Thanks** app, Arohha provides deep-link instructions to enable conditional call forwarding directly inside the authenticated carrier app.

### Path C (Zero-Forwarding Dedicated Business Number): Instant Local DID / 10-Digit VMN
Many clinics, D2C brands, real estate projects, and coaching centers prefer a dedicated receptionist line for their **Google Business Profile (Google Maps), Instagram/Meta Ads, website, and visiting cards** while keeping the owner's personal SIM completely untouched:
* With 1 click, the owner selects a clean **City Landline DID** (`040` Hyderabad, `080` Bengaluru, `022` Mumbai, `011` Delhi, `044` Chennai) or a **10-Digit Virtual Mobile Number (`+91 98XXXXXXXX` / `+91 79XXXXXXXX`)** from Arohha's verified inventory.
* Requires **zero forwarding setup** on the owner's phone and goes live in $3\text{ seconds}$.

*(Note: Legacy USSD strings are retained only behind an collapsed "Advanced / Legacy Feature Phone" drawer with a clear carrier compatibility disclaimer).*

---

## 2. How Inbound Call Forwarding Works Under the Hood (RFC 5806 SIP Diversion)

When a business owner uses **Path A** (Conditional Forwarding when Busy/Unanswered or All Calls via Native Phone Settings), Arohha uses **Regional Shared Ingress DID Pools** combined with **SIP Diversion Header Routing**:

```
[Customer (+91 90000 11111)]
       │
       │ 1. Dials Business Owner's Existing Mobile Number (+91 98490 22222)
       ▼
[Jio / Airtel / Vi VoLTE / IMS Core]
       │
       │ 2. Detects Owner is Busy / No Answer (configured via Native OS Settings / XCAP Ut)
       │ 3. Forwards call to Arohha Regional Ingress DID (+91 40 4736 2900)
       │ 4. Attaches SIP Header: Diversion: <tel:+919849022222>;reason=no-answer
       ▼
[Arohha LiveKit SIP Edge (AWS Mumbai)]
       │
       │ 5. Parses SIP INVITE Headers:
       │    - From (Caller): +919000011111
       │    - To (Ingress Pool): +914047362900
       │    - Diversion / History-Info (Business Owner): +919849022222
       │
       │ 6. Redis Lookup: GET diversion:e164:+919849022222 (<1.2ms)
       ▼
[Arohha Voice Worker Spawns with "Sri Sai Dental Clinic" Fact-Graph]
```

### 2.1 Multi-Carrier SIP Header Normalization Parser
Different Indian telecom operators format forwarded call headers differently across SIP trunks. The Arohha SIP Ingress Router implements a deterministic fallback parser in the following priority order:

1. **Priority 1 — Standard `Diversion` Header (RFC 5806):**
   ```
   Diversion: <sip:+919849022222@10.50.1.12>;reason=no-answer;counter=1
   ```
2. **Priority 2 — `History-Info` Header (RFC 7044 - Common on Airtel & Jio IMS/VoLTE):**
   ```
   History-Info: <sip:+919849022222@ims.airtel.in?Reason=SIP%3Bcause%3D486>;index=1
   ```
3. **Priority 3 — Custom CPaaS Header (`X-Exotel-Redirected-From` / `X-Original-Called-Number`):**
   * Extracted when calls ingress via HTTP/WebSocket media bridges.
4. **Priority 4 — Automatic Dedicated DID Promotion (If a Carrier Circle Strips Diversion Headers):**
   * During Step 6 of onboarding, Arohha runs an **Automated Loopback Verification Call** to the owner's number.
   * If the test call arrives at the Arohha SIP cluster **without** a `Diversion` or `History-Info` header (which happens on certain legacy BSNL exchanges), Arohha automatically assigns a **Dedicated 1-to-1 Ingress DID** from the pool to that tenant so routing maps directly via the `To` (DNIS) header with 100% reliability.

---

## 3. Physical SIM Verification Matrix (Mandatory Pre-Launch Gate)

Before Sprint 2 is marked complete, the **Senior Telecom Engineer** must execute and log real physical handset verification tests across the 4 major Indian operators in Hyderabad (`AP_TS` circle) and Mumbai (`MUMBAI` circle):

| Carrier | Test Handsets | Forwarding Path Tested | Verification Criteria |
| :--- | :--- | :--- | :--- |
| **Reliance Jio (VoLTE/5G)** | Android 15 + iOS 18 | Native OS Settings (`Ut` XCAP) + MyJio App | Verify `History-Info` / `Diversion` header presence on Busy (`486`) and No-Answer (`480`). |
| **Bharti Airtel (VoLTE/5G)** | Android 15 + iOS 18 | Native OS Settings (`Ut` XCAP) + Airtel Thanks | Verify `<1.2ms` tenant lookup and zero carrier warning prompts. |
| **Vodafone Idea (Vi)** | Android 15 + iOS 18 | Native OS Settings (`Ut` XCAP) | Verify conditional forwarding delay timer (`15s`) and CLI preservation. |
| **BSNL Mobile / Landline** | Android + Landline | Native Settings + Dedicated DID Fallback | Verify automatic fallback to Dedicated DID (`To` header routing) when `Diversion` is stripped. |