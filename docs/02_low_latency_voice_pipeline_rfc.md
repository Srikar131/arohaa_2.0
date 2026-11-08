# DOCUMENT 02: Low-Latency Voice & Media Pipeline RFC (The Sub-655ms Spec)
**Component:** Real-Time Audio Ingress, VAD, ASR, LLM Reasoning, TTS Synthesis, Barge-In Engine  
**Primary Region:** AWS Mumbai (`ap-south-1`)  
**Target Latency:** $\text{P50} \le 655\text{ ms}$ | $\text{P95} \le 920\text{ ms}$  

---

## 1. End-to-End Millisecond Latency Budget

Every millisecond between the moment a user stops speaking and the moment the first audio packet of the AI's reply hits the caller's ear is strictly budgeted:

$$\text{Total Turn Latency } (T_{\text{total}}) = T_{\text{telco\_in}} + T_{\text{vad}} + T_{\text{asr\_final}} + T_{\text{llm\_ttft}} + T_{\text{tts\_ttfb}} + T_{\text{telco\_out}}$$

| Pipeline Stage | Component / Vendor | Target P50 (ms) | Target P95 (ms) | Optimization Mechanism |
| :--- | :--- | :--- | :--- | :--- |
| **1. PSTN/SIP Ingress** | Exotel / Airtel IQ $\rightarrow$ LiveKit SIP | $35\text{ ms}$ | $55\text{ ms}$ | Direct SIP peering inside Mumbai (`ap-south-1`); zero trans-continental routing; PCMA/PCMU (G.711) passthrough. |
| **2. Denoising & Semantic VAD** | Krisp VIVA 8kHz + SmartTurn v2 | $140\text{ ms}$ | $200\text{ ms}$ | Acoustic + semantic end-of-turn classifier predicts turn completion before standard silence timeouts. |
| **3. Streaming Indic ASR** | Sarvam Saaras (Streaming WebSocket) | $110\text{ ms}$ | $160\text{ ms}$ | Audio streamed in $20\text{ ms}$ frames while user speaks; $110\text{ ms}$ is only the finalization tail after speech stops. |
| **4. LLM Time-To-First-Token** | Gemini 2.5 Flash (Vertex AI Mumbai) | $190\text{ ms}$ | $265\text{ ms}$ | Pinned Context Prefix-Caching (Fact-Graph stays warm in VRAM); streaming token output chunked at first clause boundary. |
| **5. Streaming Indic TTS** | Sarvam Bulbul v4 Flash / Cartesia | $145\text{ ms}$ | $190\text{ ms}$ | Persistent bidirectional WebSocket pool; synthesizes first phrase into $8\text{ kHz}$ PCM immediately upon first punctuation/clause. |
| **6. RTP Egress Jitter Buffer** | LiveKit Media Worker $\rightarrow$ Telco SIP | $35\text{ ms}$ | $50\text{ ms}$ | Direct RTP packetization ($20\text{ ms}$ frames) onto the active SIP media channel. |
| **TOTAL ROUND-TRIP** | **End-to-End Pipeline** | **$655\text{ ms}$** | **$920\text{ ms}$** | **Human conversational cadence threshold ($\le 700\text{ ms}$)** |

---

## 2. Real-Time Media Pipeline Architecture (Pipecat + LiveKit)

```
┌───────────────────────────────────────────────────────────────────────────────────┐
│                         INDIAN PSTN / MOBILE NETWORKS                             │
│                        (Jio / Airtel / Vi / BSNL Users)                           │
└───────────────┬───────────────────────────────────────────────────▲───────────────┘
                │ SIP INVITE (with RFC 5806 Diversion Header)       │ RTP 8kHz Audio
                ▼                                                   │
┌───────────────────────────────────────────────────────────────────┴───────────────┐
│                   TELCO SBC / SIP TRUNK (Exotel / Tata / Airtel IQ)               │
└───────────────┬───────────────────────────────────────────────────▲───────────────┘
                │ SIP over TLS + SRTP (AWS Mumbai ap-south-1)       │
                ▼                                                   │
┌───────────────────────────────────────────────────────────────────┴───────────────┐
│                         LIVEKIT SIP & WEBRTC CLUSTER                              │
│  • Extracts SIP Diversion Header (<1.2ms Redis Tenant Lookup)                     │
│  • Spawns isolated Room & attaches co-located Python/Rust Pipecat Worker          │
└───────────────┬───────────────────────────────────────────────────▲───────────────┘
                │ Raw 8kHz PCM Frames (20ms chunks)                 │
                ▼                                                   │
┌───────────────────────────────────────────────────────────────────┴───────────────┐
│                        AROHHA VOICE ORCHESTRATOR WORKER                           │
│                                                                                   │
│  [1. Krisp VIVA 8kHz Filter] ──► Strips traffic horns, TV noise, background voices│
│               │                                                                   │
│               ▼                                                                   │
│  [2. Silero VAD + SmartTurn] ──► Detects true semantic turn end vs mid-sentence   │
│               │                  pause ("Um, mera order number hai...")           │
│               ▼                                                                   │
│  [3. Sarvam Saaras ASR WS]   ──► Streams partial transcripts (Tenglish/Hinglish)  │
│               │                                                                   │
│               ▼                                                                   │
│  [4. Speculative Prefetch]   ──► Queries Fact-Graph / Redis on partial transcript │
│               │                                                                   │
│               ▼                                                                   │
│  [5. Gemini 2.5 Flash Engine]──► Uses Cached Prefix + Fact-Graph; outputs JSON    │
│               │                  control flags + conversational response stream   │
│               ▼                                                                   │
│  [6. Zero-Guess Verifier]    ──► Validates numbers/prices against Fact-Graph AST  │
│               │                                                                   │
│               ▼                                                                   │
│  [7. Sarvam Bulbul v4 TTS]   ──► Streams 8kHz μ-law/PCM audio chunks back to SIP  │
└───────────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Code-Switched Indian Language Handling (Tenglish / Hinglish / Tanglish)

Standard ASR/TTS pipelines fail when an Indian caller says:  
*"Anna, tomorrow morning 10 o'clock ki Dr. Ramesh appointment available undha? Fees entha?"*

### 3.1 ASR Configuration Rules
* **Language Mode:** Set Sarvam Saaras to `auto-code-switch` with regional prior derived from the business's primary city code or configured state (e.g., `te-IN` + `en-IN` for Hyderabad/Vijayawada; `hi-IN` + `en-IN` for Delhi/Mumbai).
* **Numeric & Entity Normalization:** Force ASR post-processing to normalize spoken numbers into digits (`"ten thirty"` $\rightarrow$ `10:30`, `"fifteen hundred"` $\rightarrow$ `1500`) so downstream Fact-Graph matching is 100% deterministic.

### 3.2 Dynamic Clause-Boundary Chunking for Streaming TTS
Never wait for the LLM to finish generating a full paragraph before calling TTS. The orchestrator buffers LLM tokens until it hits a **Natural Clause Boundary**:
* Punctuation tokens: `[., ?, !, ।, —, ;, :]`
* Conjunction boundaries after $\ge 6$ words: `["kani", "lekin", "and", "but", "so", "mariyu", "aur"]`

As soon as the first clause (`"Avunu sir, repu udayam 10 AM ki slot khali ga undi."`) is verified by the Numeric Guardrail, it is dispatched immediately over the open TTS WebSocket while Gemini generates the second sentence.

---

## 4. Sub-150ms Barge-In & Interruption State Machine

Indian callers frequently interrupt with *"Haan haan"*, *"Sare"*, or *"No, not tomorrow, Friday!"*

### 4.1 Barge-In Differentiator (Backchannel vs. True Interruption)
If the AI immediately goes silent every time a caller says *"Hmm"* or *"Achha"*, the conversation feels robotic and broken. Arohha implements a two-tier interruption detector:

1. **Acoustic Trigger ($0\text{ ms} - 120\text{ ms}$):**
   * Caller audio energy exceeds VAD threshold after Krisp noise suppression.
   * **Action:** Do NOT cancel the LLM/TTS stream yet. Immediately duck (attenuate) outbound AI audio volume by $-12\text{ dB}$ so the caller feels heard.
2. **Semantic Classification ($120\text{ ms} - 280\text{ ms}$):**
   * Fast partial ASR evaluates the spoken token:
     * **Case A — Backchannel (`"hmm"`, `"haan"`, `"ok"`, `"avunu"`, `"achha"`):** Restore AI audio volume to $0\text{ dB}$ and continue speaking seamlessly.
     * **Case B — True Interruption ($\ge 2$ words or negation token like `"ruko"`, `"wait"`, `"no"`, `"kadhu"`, `"nahi"`):**
       1. Send `CLEAR_BUFFER` signal to LiveKit SIP egress (flushes queued RTP packets in $<15\text{ ms}$).
       2. Cancel active TTS and LLM generation tasks.
       3. Truncate the assistant's transcript in conversation memory to the exact word marker that was actually played out to the caller (tracked via RTP timestamp counters).

---

## 5. Acoustic Filler & Latency Masking Protocol

When an enterprise tool call (Surface C) or database query takes $>450\text{ ms}$:
1. At $T = 450\text{ ms}$ of waiting, the orchestrator automatically injects a pre-synthesized, zero-cost cached audio clip matching the active voice persona and language:
   * **Tenglish:** *"Okka nimisham sir, check chestunnanu..."*
   * **Hinglish:** *"Ek second ji, main abhi check kar rahi hoon..."*
   * **English:** *"Just a moment while I check that for you..."*
2. This resets the caller's psychological wait timer and prevents "Hello? Are you there?" hang-ups.