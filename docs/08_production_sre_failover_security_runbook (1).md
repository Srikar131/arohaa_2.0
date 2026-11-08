# DOCUMENT 08: Production SRE, 100% India-Sovereign Failover & Security Runbook
**Component:** High-Availability Topology, Sub-Second Model Failover (Strictly Pinned to India), Telco Emergency PSTN Bypass, Sprint Execution Plan  
**Target Availability:** $99.95\%$ ($< 21.9\text{ minutes}$ unplanned downtime/month)  
**Data Residency Rule:** **100% of Primary AND Failover Inference/Audio Processing Must Remain Physically Inside India (`ap-south-1` Mumbai / `ap-south-2` Hyderabad / `asia-south1` Mumbai / `asia-south2` Delhi). Zero Cross-Border Failover Permitted.**  

---

## 1. 100% India-Sovereign Multi-Vendor Circuit Breaker & Hot-Swap Matrix

To comply strictly with **Document 06 (DPDP Act 2026 & BFSI Data Localization)**, no failover path is ever permitted to route audio, transcripts, or prompts outside Indian borders (e.g., never to Singapore or US endpoints). Every primary and fallback provider is physically hosted in **Mumbai, Hyderabad, or Delhi**:

| Pipeline Layer | Primary Provider (India) | Health Check / Trip Condition | 100% India-Sovereign Hot-Swap Fallback | Failover Time |
| :--- | :--- | :--- | :--- | :--- |
| **1. SIP Telephony** | Exotel / Tata Tele (Mumbai POP) | SIP `503 Service Unavailable` or RTP packet loss $> 4\%$ | Secondary Trunk: **Airtel IQ (Mumbai/Hyderabad SBC)** via DNS SRV priority + outbound retry. | $< 250\text{ ms}$ |
| **2. Streaming ASR** | Sarvam Saaras (India Sovereign Cluster) | WebSocket disconnect or partial transcript lag $> 400\text{ ms}$ | Hot-swaps to **Google Cloud Speech-to-Text Chirp 2 (`asia-south1` Mumbai)** OR **Self-Hosted Whisper-Large-v3-Turbo-Indic (`ap-south-1` GPU)**. | $< 180\text{ ms}$ |
| **3. LLM Reasoning** | Gemini 2.5 Flash (Vertex AI `asia-south1` Mumbai) | TTFT $> 650\text{ ms}$ or HTTP `429 / 5xx` | **Tier-1 Fallback:** Vertex AI `asia-south2` (Delhi). **Tier-2 Fallback:** Self-Hosted vLLM `Qwen-2.5-32B-Instruct-AWQ` on AWS Mumbai (`ap-south-1` `g6e.2xlarge`). | $< 280\text{ ms}$ |
| **4. Streaming TTS** | Sarvam Bulbul v4 Flash (India Cluster) | TTFB $> 380\text{ ms}$ or WebSocket error | Hot-swaps to **Self-Hosted Open-Weight Indic TTS (`Indic-Parler-TTS` / `Orpheus-Indic-3B`)** on AWS Mumbai GPU OR **Google Cloud TTS (`asia-south1` Mumbai)**. | $< 200\text{ ms}$ |

---

## 2. The Ultimate Safety Net: Telco Emergency PSTN Bypass

What happens if both Mumbai (`ap-south-1`) and Delhi/Hyderabad fallback inference endpoints degrade simultaneously? **A business owner must never lose customer calls, and data still never leaves India.**

1. **Edge SIP Health Probe (Every $3\text{ seconds}$):**
   * The Telco SBC / Cloud Edge monitors the LiveKit SIP Ingress health endpoint in Mumbai.
2. **Automatic Call Bridging to Human Fallback:**
   * If the Arohha SIP cluster fails to respond to a `SIP INVITE` within $1500\text{ ms}$ (or if both primary and India-sovereign fallback LLM/TTS workers fail mid-call):
   * The edge SIP dialplan immediately issues a `SIP 302 Moved Temporarily` or bridges the call directly to the business owner's configured `fallback_human_e164` (e.g., receptionist mobile or alternate desk phone).
   * **Loop Prevention Guard:** If the owner's primary number itself was forwarded to Arohha, the router inspects the `Diversion` header and never forwards back to the same number; instead, it plays a pre-cached carrier announcement and fires an immediate WhatsApp alert to the owner.

---

## 3. Infrastructure-as-Code (Kubernetes / EKS Sizing Blueprint in `ap-south-1`)

* **Control Plane & API (`arohha-core-api`):** 3x `c7g.xlarge` (AWS Graviton3) across `ap-south-1a`, `1b`, `1c`.
* **Real-Time Media & Voice Workers (`arohha-voice-workers`):** Auto-scaling group of `c7i.2xlarge` nodes ($\sim 45$ concurrent calls/node).
* **Sovereign GPU Inference & Fine-Tuning Pool (`arohha-sovereign-gpu`):**
  * 2x `g6e.2xlarge` (NVIDIA L40S 48GB VRAM) across `ap-south-1a` and `1b` running:
    1. Warm standby vLLM (`Qwen-2.5-32B-Instruct-AWQ`) for zero-egress India failover.
    2. Self-hosted Open-Weight Indic TTS (`Orpheus-Indic-3B` / `F5-TTS-Indic`) for custom LoRA voice adapters and TTS failover.
* **Data Layer:** PostgreSQL 16 (`db.r7g.large` Multi-AZ) + Redis 7.2 Cluster (`cache.r7g.large` Multi-AZ) in `ap-south-1`.

---

## 4. Gated 4-Sprint Build Sequence (With Mandatory Stop-for-Review Gates)

No agent or engineer may advance to the next sprint without passing the **Red-Team Reviewer Gate** and receiving explicit **Founder Approval**:

* **Phase 0 (Pre-Sprint): Contract Audit & Mock Adapter Verification** $\rightarrow$ **STOP FOR REVIEW**
* **Sprint 1 (Days 1–7): Core Voice Pipeline, Entity-Bound Fact-Graph & Verifier** $\rightarrow$ **STOP FOR REVIEW**
* **Sprint 2 (Days 8–15): Telecom SIP Ingress, Native Forwarding Verifier & WhatsApp Bridge** $\rightarrow$ **STOP FOR REVIEW**
* **Sprint 3 (Days 16–23): Whole-Paise Ledger (`₹6.00/min`), TRAI/DPDP Gate & 14-Page UI** $\rightarrow$ **STOP FOR REVIEW**
* **Sprint 4 (Days 24–30): Surface B/C APIs, India-Only Chaos Drills & Pilot Launch** $\rightarrow$ **FINAL SIGN-OFF**