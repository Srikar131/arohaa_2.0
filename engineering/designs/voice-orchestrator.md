# Design: voice-orchestrator

**Goal.** Run one real-time conversation per call: resolve the tenant, speak only verified facts, stay within the latency target, handle interruptions, and keep billing correct.

**Constraints.**
- Target P50 ≤ 655 ms, P95 ≤ 920 ms, end to end (SC-001, SC-058).
- Nothing unverified reaches TTS (FR-03). No network in the verifier (SC-035).
- All inference in India (FR-02). `asia-south1` only for the LLM (SC-131, SC-133).
- Pipecat 1.15.0 on LiveKit (SC-162).

**Design.** One worker process per room. The pipeline is: LiveKit input, noise filter, VAD and turn detection, Sarvam Realtime ASR, Gemini stream, header parser and clause chunker, Zero-Guess Verifier, pre-TTS normalizer, Sarvam TTS, custom gain stage, LiveKit output. Before answering, the worker resolves the tenant, loads maps into memory and reserves the first pulse. A timer renews pulses at 25 s, 55 s, 85 s. Telemetry reports every stage per turn.

**Rejected alternatives.**
- LiveKit Agents instead of Pipecat: Doc 02 specifies Pipecat, and P0-V3 found what we need there.
- Gemini Live API: not supported for in-region ML processing outside the US and EU.
- `responseSchema` for the header: it cannot produce header-then-speech (SC-135).
- A separate verifier service: it would add a network hop on every clause.

**Failure modes.** ASR, LLM or TTS failure: circuit breaker, then a human, because no India fallback works yet (SC-151). Worker crash: the control plane transfers the SIP leg and the reconciler settles. Malformed header: treated as a block. Reservation failure at start: no LLM or TTS. Renewal failure: one-sentence wrap-up. SDK retries are off on the voice path.

**Test plan.** Verifier attack suites (P0-S1). Latency harness (P0-S3). Barge-in experiments (P0-S5). Chaos drills S4-13 to S4-15. Provider mocks for offline tests.

**Rollback.** Workers are stateless between calls. Roll back the image, and calls in progress finish on the old version.
