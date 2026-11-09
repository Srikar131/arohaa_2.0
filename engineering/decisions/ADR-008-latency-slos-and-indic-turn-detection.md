# ADR-008: Latency targets and Indic turn detection

**Status:** Decided by the founder on 2026-11-09 (FR-20, FR-21). The design below is the Chief Architect's reading, to be measured in Wave 1.

**Context.** Phase 0 measured P50 1.96 s and P95 4.6 s from the caller's last word to first audio, against 0.655 s and 0.92 s. Smart Turn failed to end 80% of Telugu and 85% of Tenglish turns, which then waited about 3.2 s for the silence fallback instead of about 0.3 s.

**Decision: targets (FR-20).**

| What | Target |
| :--- | :--- |
| Perceived response start | Pre-cached backchannel or filler at 320 to 450 ms, when turn generation exceeds 450 ms |
| Verified first factual clause, this laptop and local development | P50 ≤ 1,150 ms, P95 ≤ 1,850 ms |
| Verified first factual clause, co-located in Mumbai (`ap-south-1`) | P50 ≤ 850 ms |

Gemini starts early on a stable partial transcript where it is safe to do so. Nothing is spoken until the verifier has passed it.

**Decision: Indic turn detection (FR-21).** On Telugu, Tenglish, Hindi and Hinglish calls, Smart Turn is replaced by three signals:
1. Silero acoustic VAD, 350 ms of silence.
2. Final-suffix and particle detection on the interim transcript: `undha`, `andi`, `entha`, `cheppandi`, `kavali`, `lo`, `hai`, `kya`, `ji`, `na`.
3. Sarvam ASR interim stability.

English calls keep Smart Turn.

**Rejected.** Silero alone: at 0.3 to 0.5 s windows it ended every unfinished sentence early (E-06). Smart Turn on Indic languages: it is the cause of the problem. Krisp: still behind a mock (SC-164).

**Risks.**
- A 350 ms window is expected to fire at about 400 ms on this machine (E-06: 327 to 369 ms P50 at 0.3 s, 438 to 461 ms at 0.4 s), so the 400 ms target has almost no margin.
- `lo` and `na` are also common mid-sentence words, so a pause after one can end a turn early. An early cut is worse for the caller than a slow turn.
- A speculative start on a partial transcript costs tokens when the partial is wrong. The saving is unmeasured.

**Acceptance in Wave 1.** Turn-close time and early cuts per language on the E-06 clips, with no vendor calls. Verified first clause P50 and P95 on the integrated pipeline. If a target is missed, the numbers go to the founder and the target is not changed by any agent.

**Rollback.** The detector is chosen per language in configuration.
