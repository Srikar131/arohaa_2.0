# P0-V3: LiveKit, Pipecat, Krisp and turn detection check

**Owner:** Role 06 (Senior Voice AI Engineer)
**Read:** Docs 02, 04, 08, 12; `engineering/spec-corrections.md`; `engineering/briefs/README.md`
**May change:** `engineering/vendor-check/03-realtime-media.md` only
**Goal:** Find out what LiveKit and Pipecat really expose for the things Doc 02 and Doc 04 assume, from official docs and the official source repositories as of today.

## Questions

**LiveKit SIP**
1. Does LiveKit SIP expose the `Diversion` and `History-Info` headers of an inbound INVITE to the application? Exactly how (trunk `headers_to_attributes`, `include_headers`, attribute names)? Cite the docs and the source code in the official `livekit/sip` repository. Can routing to a room or dispatch rule depend on them before the call is accepted? (Docs 02:42, 04:47-54)
2. Self-hosting: what does LiveKit SIP require (ports, Redis, public IP)? TLS, SRTP and mutual TLS support (Docs 01:80, 02:38, 09:82). Supported codecs, and is PCMA (A-law) supported as well as PCMU? Can it answer an INVITE with 302, or do call transfer through REFER (Docs 08:29, 13:92)? What does it do about jitter buffering, and is that configurable?

**Barge-in budget**
3. Doc 02:106 says `CLEAR_BUFFER` flushes queued RTP in under 15 ms. Does any such signal exist in LiveKit? What does exist (`AudioSource.clear_queue`, `queue_size_ms`, and so on)? Where can audio be queued on the way to the caller (agent queue, room, SIP bridge, carrier), and which of these can we actually flush?
4. Doc 02:108 says the assistant transcript is truncated to the exact word played, tracked via RTP timestamp counters. Do LiveKit or Pipecat expose RTP timestamps or playout position to the application? What is the documented way to know which words were actually played?

**Pipecat**
5. Current Pipecat version and Python requirement. LiveKit transport status. Which of Sarvam ASR and TTS, Cartesia TTS, Google Vertex LLM, Silero VAD, and Krisp filters have official Pipecat services?
6. How interruptions work in Pipecat: which frames, how output audio is cleared, how the assistant context is truncated after an interruption, and whether word-level timestamps from TTS drive that truncation. Which TTS services provide word timestamps? Does Sarvam?
7. Can Pipecat duck output audio without cancelling (Doc 02:101), or does that need a custom processor?

**Krisp and turn detection**
8. Does "Krisp VIVA" exist under that name? Are 8 kHz models offered? Licensing terms, price model, whether audio stays on our server, and whether the SDK needs to call home.
9. `SmartTurn v2` (Doc 02:17): current version of Pipecat's Smart Turn model, licence, published inference time on CPU, sample rates supported, and how it combines with Silero VAD. What silence window is needed before it runs? Is the 140 ms P50 in Doc 02:17 plausible on published figures?

## Acceptance tests

- Every question has a verdict and a source URL (docs page or a specific file in the official repository at a named version), or `UNVERIFIABLE` with the reason.
- The file ends with a list of the experiments that must be run locally to settle what the documentation could not.
