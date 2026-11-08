# P0-S3: End-of-speech to first spoken clause

**Owner:** Role 06 (Senior Voice AI Engineer)
**Read:** Docs 02, 03, 11; `engineering/vendor-check/01-llm-vertex.md`, `02-speech.md`, `03-realtime-media.md`; `engineering/spec-corrections.md` (SC-001, SC-056, SC-058, SC-141 to SC-145, SC-165, FR-08, FR-11); `engineering/spikes/s2-llm-benchmark/`
**May change:** `engineering/spikes/s3-turn-latency/`, `engineering/spikes/spend-ledger.csv` (through the shared guard only)
**Depends on:** P0-S1 (verifier), P0-S2 (spend guard and model results), founder's keys
**Spending:** under FR-11, S3's limit is ₹800 of the Phase 0 total, enforced by `engineering/spikes/common/spend_guard.py`.

## Goal

The founder's first question: **how long from the moment the caller stops speaking to the first spoken clause, including the control header and verifier?** Measure it with real vendors from this computer and report P50 and P95. Do not lower the 655 ms target.

## Method

A real sequential run on a monotonic clock, one utterance at a time. Do not add up stage percentiles (SC-058).

Synthetic caller audio only: generate utterances with the TTS vendors, band-limit to 8 kHz, in `te-IN`, `hi-IN`, `en-IN`, Tenglish and Hinglish. Use the exact sample where voice ends as `t0`. Stream audio in real time in 20 ms frames.

Stages recorded per turn:
1. `T_vad`: `t0` to turn-complete, with Silero and Smart Turn v3.2 (this covers experiment E-06). VAD `stop_secs` at 0.2, 0.15 and 0.1. Report accuracy per language, including Telugu, where Smart Turn does not claim support. Krisp stays mocked (FR-10), so its share is not measured and must be marked so.
2. `T_asr_final`: turn-complete to final transcript on Sarvam Realtime (`saaras:v3-realtime` and `saaras:v4`, SC-141). If Realtime is not enabled on the key, use the GA socket and say so.
3. `T_llm_ttft`, `T_header`, `T_first_clause` on the model or models P0-S2 recommends, in the cache mode it recommends. Native script for Indic words (SC-143).
4. `T_verify`: the P0-S1 verifier on the real header and clause.
5. `T_normalize`: Track A is not built yet. Say so and report Doc 11's 1.8 ms as an unmeasured budget.
6. `T_tts_ttfb`: first audio byte on Sarvam `bulbul:v4-flash` over WebSocket, and on Cartesia `sonic-3.6` under FR-08 (synthetic text only).
7. Telco legs (`T_telco_in`, `T_telco_out`): cannot be measured without real calls. Report them as Doc 02's budget figures and label them `ASSUMED, NOT MEASURED`.

**Network offset, kept separate (FR-11).** For each vendor host, at least 100 TCP plus TLS connect-time samples through the run. Primary result is "measured from this computer". Secondary, clearly labelled, is "estimated from a Mumbai host" with the measured round trips subtracted.

**Sample size:** at least 100 turns per configuration, spread over the 5 language modes. Report every configuration you ran, not only the best one.

## If 655 ms does not hold

Bring options with numbers. Measure what you can, within budget:
- Header shortened to claims-only (SC-036), against the full format.
- Starting the LLM speculatively on a stable partial transcript.
- Sending text to TTS as it streams with playback gated on verification, if the provider supports it.
- A smaller first clause, or a verified short opener.
- Pre-cached filler audio to mask the wait (how much perceived delay it hides is a judgement, so label it).

The Chief Architect takes these to the founder. Do not lower the target yourself.

## Acceptance tests (paste real output)

1. A table per configuration: n, P50 and P95 for every stage and for the total, measured from this computer.
2. The same with the Mumbai estimate, labelled as an estimate.
3. Turn-detection accuracy per language.
4. Raw per-turn JSON in `engineering/spikes/s3-turn-latency/results/`.
5. Spend ledger total after the run.
6. Plain statement: does P50 ≤ 655 ms and P95 ≤ 920 ms hold, yes or no, and with what assumptions.

This is a heavy step. Run it alone, check at least 1 GB free before starting, and commit with clear messages and no AI attribution. Never commit keys.
