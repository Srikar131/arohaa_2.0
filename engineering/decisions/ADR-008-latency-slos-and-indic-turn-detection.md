# ADR-008: Latency targets and Indic turn detection

**Status:** Decided by the founder on 2026-11-09 (FR-20, FR-21, FR-29). To be measured in Wave 1.

**Context.** Phase 0 measured P50 1.96 s and P95 4.6 s from the caller's last word to first audio, against 0.655 s and 0.92 s. Smart Turn failed to end 80% of Telugu and 85% of Tenglish turns, which then waited about 3.2 s for the silence fallback instead of about 0.3 s.

**Decision: targets (FR-20).**

| What | Target |
| :--- | :--- |
| Perceived response start | Pre-cached backchannel or filler at 320 to 450 ms, when turn generation exceeds 450 ms |
| Verified first factual clause, this laptop and local development | P50 ≤ 1,150 ms, P95 ≤ 1,850 ms |
| Verified first factual clause, co-located in Mumbai (`ap-south-1`) | P50 ≤ 850 ms |

The clause target is measured from the end of the caller's voice to the moment the first factual clause has passed the verifier, as in P0-S3. Gemini starts early on a stable partial transcript where it is safe to do so. Nothing is spoken until the verifier has passed it.

**Decision: Indic turn detection (FR-21, FR-29).** On Telugu, Tenglish, Hindi and Hinglish calls, Smart Turn is replaced by:
1. Silero acoustic VAD for silence.
2. Sarvam ASR interim stability, to read the last words reliably.
3. A sentence-final marker in the last stable word: `undha`, `entha`, `cheppandi`, `kavali`, `andi`, `kya`, `hai`, `bataiye`.

With a marker and 350 ms of silence, the turn closes, at about 400 to 450 ms in total. With no marker, the turn closes after 650 ms of silence. `lo` and `na` are not triggers, because they occur mid-sentence. English calls keep Smart Turn.

**Rejected.** Silero alone at short windows: at 0.3 to 0.5 s it ended every unfinished sentence early (E-06). Smart Turn on Indic languages: it is the cause of the problem. Krisp: still behind a mock (SC-164).

**Risks.**
- `hai` and `andi` can also end a clause inside a longer sentence, so a pause after one can cut a caller off. An early cut is worse for the caller than a slow turn.
- A 650 ms fallback is still far shorter than a natural thinking pause in some speech.
- A speculative start on a partial transcript costs tokens when the partial is wrong. The saving is unmeasured.

**Acceptance in Wave 1.** Turn-close time and early cuts per language on the E-06 clips, with no vendor calls. Verified first clause P50 and P95 on the integrated pipeline, in small smoke runs (FR-32). If a target is missed, the numbers go to the founder and the target is not changed by any agent.

**Rollback.** The detector and its markers are configured per language.
