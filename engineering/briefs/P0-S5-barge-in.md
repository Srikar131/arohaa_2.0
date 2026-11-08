# P0-S5: Barge-in flush, word tracking, ducking and bridge path

**Owner:** Role 06 (Senior Voice AI Engineer)
**Read:** Doc 02 §4; `engineering/vendor-check/03-realtime-media.md` (Q3 to Q7, experiments E-03, E-04, E-05, E-08, E-09); `engineering/spec-corrections.md` (SC-053, SC-157, SC-159 to SC-163, FR-08, FR-11)
**May change:** `engineering/spikes/s5-barge-in/`, `engineering/spikes/spend-ledger.csv` (through the shared guard only)
**Depends on:** P0-B1 (local stack), P0-S2 (spend guard)
**Spending:** at most ₹200 of the Phase 0 total, for E-04 only.

## Goal

Answer two of the founder's questions with measurements: can queued audio be flushed within the barge-in budget, and can we track which words were actually played, under Pipecat and LiveKit?

## Experiments

- **E-03 Flush tail.** Publish known audio, trigger `InterruptionFrame`, capture RTP at a local SIP user agent. Time from interruption to last audible RTP, for `audio_out_queue_size_ms` of 1000, 200, 100 and 50, and the `queue_size_ms=0` path with 10 ms chunks. Record underruns. Recommend a setting.
- **E-04 Word truncation.** With Cartesia (word timestamps, synthetic text, FR-08) and Sarvam (no word timing), compare the committed assistant text with the words actually present in captured RTP. Measure overshoot and undershoot, in words and milliseconds. Confirm that the bias never keeps unheard words. Check whether Pipecat issue #4996 reproduces on v1.15.0.
- **E-05 Ducking.** Build the custom gain stage (SC-163). Measure VAD onset to -12 dB in captured RTP, restore time, and artifacts, across queue sizes and VAD `start_secs`. Doc 02 and Doc 13 require under 120 ms.
- **E-08 Media path.** Confirm sample rates and frame sizes reaching Pipecat, measure added bridge latency and CPU, and compare `enable_jitter_buffer` off and on under simulated jitter and loss.
- **E-09 Worker attachment.** INVITE to worker joined, and one worker per room.

Use local Docker with memory limits, a local SIP user agent, and synthetic audio only. No real calls.

## Acceptance tests (paste real output)

1. For each experiment: n, P50, P95 and the raw capture summary.
2. A plain statement for the flush: what can be flushed, how fast, and what audio the caller still hears after a true interruption.
3. A plain statement for word tracking: how accurate, whether it ever keeps unheard words, and what we do for Sarvam.
4. Measured duck time against 120 ms. If it misses, say so.
5. A recommended queue size and jitter setting.

This is a heavy step. Run it alone, with the stack down when you finish. Commit with clear messages and no AI attribution.
