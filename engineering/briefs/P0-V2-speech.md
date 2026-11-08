# P0-V2: Speech vendors and open-weight models check

**Owner:** Role 03 (Senior AI Research Scientist)
**Read:** Docs 02, 05, 08, 09, 10, 11, 12; `engineering/spec-corrections.md` (especially FR-02, FR-05, FR-08, FR-12); `engineering/briefs/README.md`
**May change:** `engineering/vendor-check/02-speech.md` only
**Goal:** Confirm or replace every speech provider and model the specs name, from official sources as of today.

## Questions

**Sarvam (primary ASR and TTS)**
1. Where does Sarvam process audio and text? Official privacy, security or DPA statements about India-only processing and hosting.
2. Streaming ASR: exact WebSocket endpoint for transcription (Doc 12:87 points at `speech-to-text-translate/ws`, which sounds like translation, not transcription). Current model names (Doc 02 says "Saaras"). Accepted sample rates and codecs (8 kHz G.711?). Partial and final result behaviour.
3. Is there an `auto-code-switch` mode with regional priors (Doc 02:80)? Is there a numeric normalization option that turns spoken numbers into digits (Doc 02:81)?
4. TTS: does "Bulbul v4 Flash" exist (Docs 02:20, 05:28, 08:17)? Current model names, streaming WebSocket endpoint, output formats and sample rates, languages (te-IN, hi-IN, en-IN), pronunciation or lexicon controls.
5. Official prices: ASR (per second or per hour, and is it billed on all audio or only speech? Doc 05:26 assumes VAD-gated speech seconds at ₹0.0166/s), TTS per character (Doc 05:28 assumes ₹0.0005/char). Concurrency and rate limits.

**Cartesia (scoped exception, FR-08)**
6. Where does Cartesia process data? Is any India region offered? Current Sonic model names (Docs 09:114 and 11:8 say Sonic-2), Telugu and Hindi support, WebSocket API, word timestamps, output formats, price per character or credit.

**Google speech fallbacks**
7. Speech-to-Text v2: is Chirp 2 or Chirp 3 active and available in `asia-south1`? Lifecycle status, streaming support, te-IN and hi-IN support. (Docs 08:15, 09:98, 12:100)
8. Cloud Text-to-Speech: is there an `asia-south1` regional endpoint where processing stays in India (Doc 08:17)? Which voices cover te-IN and hi-IN there?

**Open-weight models.** For each one give exact Hugging Face or official repository ID, whether it exists under that name, licence and whether commercial use is allowed, languages, gated or not, last update, and any published latency or hardware figures:

9. `Orpheus-Indic-3B`, `svara-TTS`, `Indic-Parler-TTS`, `F5-TTS-Indic` (Docs 08:17, 08:41, 09:115, 11:13). Which of these can really take LoRA adapters (Doc 11:45 assumes `q_proj`, `v_proj`, `k_proj`, `out_proj`)?
10. `Whisper-Large-v3-Turbo` and the `Whisper-Large-v3-Turbo-Indic` named in Doc 08:15. If the Indic variant does not exist, name the real open-weight options for te-IN and hi-IN streaming ASR.
11. `Qwen-2.5-32B-Instruct-AWQ` on vLLM (Docs 08:16, 08:40, 12:98): does it exist, licence, is the AWQ quantization supported by current vLLM?

## Acceptance tests

- Every question has a verdict and a source URL, or `UNVERIFIABLE` with the reason.
- The file ends with a table covering each fallback in Doc 08 §1 (ASR and TTS rows) and Doc 09 A02: `CONFIRM` or `REPLACE`, with the replacement named, and whether a working India-based fallback exists for that layer. If none exists, say so plainly, because FR-02 then sends the call to a human.
