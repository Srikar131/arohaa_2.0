# DOCUMENT 11: Voice Naturalness R&D, Prosody Fine-Tuning & Canary Model Release Specification
**Component:** Acoustic Naturalness Engine, Phoneme & Numerals Normalizer, Open-Weight LoRA/DPO Voice Fine-Tuning Pipeline, Closed-API Lexicon Adapter, Blind MOS Arena, Canary Release Gatekeeper  
**Target Naturalness Score:** $\text{MOS} \ge 4.75 / 5.00$ across $8\text{ kHz}$ Cellular and $24\text{ kHz}$ WebRTC  

---

## 1. Architectural Distinction: Closed-API TTS vs. Self-Hosted Open-Weight Indic TTS
Because third-party commercial TTS APIs (**Sarvam Bulbul v4 Flash** and **Cartesia Sonic-2**) are closed-weight APIs that do not expose internal neural weights for external customer LoRA training, Arohha runs a **Dual-Track Voice Improvement Architecture**:

| Track | Target Models | How Naturalness & Pronunciation Are Improved | Where It Runs |
| :--- | :--- | :--- | :--- |
| **Track A: Closed-API Pre-Synthesis Adapter** | Sarvam Bulbul v4 Flash, Cartesia Sonic-2 API, Google Cloud TTS Mumbai | **Zero-Weight Pre-TTS Conditioning:** Deterministic Indic Currency/Number Expander + Tenant Phoneme Lexicon Substitution (native Telugu/Devanagari/IPA respelling) + Clause-Boundary Micro-Pause & Pace Conditioning. | In-memory inside `voice-orchestrator` (`< 1.8ms` overhead). |
| **Track B: Self-Hosted Open-Weight LoRA & DPO Training** | **Orpheus-Indic-3B**, **Indic-Parler-TTS (AI4Bharat)**, **F5-TTS-Indic** | **True Neural Weight Fine-Tuning (LoRA + DPO):** Trains `r=16, alpha=32` LoRA adapters on 24kHz audio slices and linguist-corrected prosody transcripts captured from Admin Page A07. | Self-hosted on AWS Mumbai (`ap-south-1`) `g6e.2xlarge` (NVIDIA L40S 48GB GPU). |

---

## 2. Track A: The 4-Stage Pre-TTS Text & Prosody Normalizer (`< 1.8ms` — Works on ALL Models)

Even on closed-API models like Sarvam Bulbul v4, raw LLM text causes pronunciation errors unless pre-processed. Before any verified LLM clause hits the TTS WebSocket:

1. **Stage 1 — Currency & Numeric Spoken Expander:**
   * Converts `"₹2,400"` based on the tenant's `code_switch_ratio`:
     * Tenglish / Hinglish Natural Mode $\rightarrow$ `"twenty-four hundred rupees"`
     * Pure Telugu Mode $\rightarrow$ `"rendu vela naluguvandala rupayalu"`
2. **Stage 2 — Tenant & Global Phoneme Lexicon Substitution:**
   * Replaces English-spelled Indian localities and honorifics (`"Madhapur"`, `"Gachibowli"`, `"Chinchwad"`, `"Dr. Raghavendra garu"`) with their exact native script or phonetic respelling (`"మాధాపూర్"`, `"గచ్చిబౌలి"`, `"चिंचवड"`) so closed-API TTS engines pronounce them with 100% native phoneme accuracy.
3. **Stage 3 — Discourse Marker & Micro-Pause Injection:**
   * Injects natural conversational punctuation and pacing markers after polite Indian openers (`"Avunu sir, ..."`, `"Ji bilkul, ..."`).
4. **Stage 4 — $8\text{ kHz}$ Cellular Presence Filter:**
   * Applies a $+2.5\text{ dB}$ presence shelf at $2.4\text{ kHz}$ prior to G.711 $\mu$-law quantization so consonants cut through cellular network compression.

---

## 3. Track B: Closed-Loop Open-Weight LoRA Fine-Tuning Pipeline (Admin A07 $\rightarrow$ Admin A06)

For our sovereign self-hosted models (`Orpheus-Indic-3B` and `Indic-Parler-TTS` running on AWS Mumbai `g6e.2xlarge` GPUs):

1. **Detection & Flagging (Admin Page A07 — Live Call Tap):**
   * Automated acoustic telemetry flags any turn where the caller says *"Huh? What did you say?"* (`repeat_ask_event = true`) OR a QA supervisor clicks **[Flag Turn for A06 Fine-Tuning]**.
2. **PII Redaction & 4-Second Audio Slicing:**
   * Background worker slices the $24\text{ kHz}$ audio buffer, scrubs personal names/phone numbers, and writes to `prosody_finetune_dataset`.
   * If the issue is a simple proper-noun mispronunciation, it is immediately promoted to **Track A (`tenant_phoneme_lexicons`)** so both Closed-API and Open-Weight models benefit within $1\text{ second}$.
   * If the issue is prosodic cadence, emotional warmth, or mid-sentence code-switching intonation, it is queued for **Track B (`OPEN_WEIGHT_LORA`)**.
3. **LoRA Adapter Training on AWS Mumbai `g6e.2xlarge`:**
   * Runs PyTorch PEFT LoRA training (`rank=16`, `target_modules=["q_proj", "v_proj", "k_proj", "out_proj"]`) on `Orpheus-Indic-3B`, saving the $45\text{ MB}$ adapter to `s3://arohha-prod-mumbai-call-vault/lora-checkpoints/` and hot-reloading it into the Mumbai GPU inference pool.

---

## 4. The 4-Stage Model Release Gatekeeper (Controls Customer Visibility)

No voice profile (whether a Track A Closed-API Lexicon Adapter or a Track B Open-Weight LoRA Checkpoint) ever goes directly to 100% of customers:

| Stage Code | Traffic Allocation | Visibility in Customer App | Automated Promotion / Rollback Criteria |
| :--- | :--- | :--- | :--- |
| **`1. INTERNAL_LAB`** | $0\%$ Live Traffic | Hidden from customers; visible only in Admin A06 and P04 Sandbox. | Must achieve $\text{MOS} \ge 4.60$ and $\text{TTFB} \le 150\text{ ms}$ on the 500-utterance Indic Golden Suite. |
| **`2. SHADOW_EVAL_5`** | $5\%$ Shadow Mode | Hidden from customers; synthesizes audio silently in parallel on 5% of calls. | P95 TTFB must remain $\le 195\text{ ms}$ with $0.00\%$ worker errors over 1,000 turns. |
| **`3. CANARY_15`** | $15\%$ Opt-In / Beta | Visible with `[Canary Preview]` badge in Customer Page P01 & P04. | **Auto-Rollback** triggers if `caller_repeat_ask_rate > 2.2%` or `hangup_under_5s > 3.0%`. |
| **`4. PRODUCTION_GA`** | $100\%$ General Availability | Default recommended voice in Customer Onboarding (P01) & Fact-Graph Studio (P03). | 1-click instant rollback to previous GA checkpoint in `< 500ms` via Redis flag. |