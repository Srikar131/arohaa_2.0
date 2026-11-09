# Measurements

Real numbers from Phase 0. Every latency and cost figure in the documents is a hypothesis until it appears here. Each result states where and how it was measured.

Machine: 8 GB Windows laptop, usually under memory pressure. Results from this computer are not production results.

## End-of-speech to first spoken clause

Measured on 2026-11-09 from this computer with real vendors: one monotonic clock, one turn at a time in real time, synthetic 8 kHz caller audio in 5 language modes, nearest-rank percentiles, warm-up turns excluded. Raw per-turn data is in `engineering/spikes/s3-turn-latency/results/`, and `analyze_results.py` regenerates every table.

**Does P50 ≤ 655 ms and P95 ≤ 920 ms hold? No, in every configuration.**

Assumptions: the phone legs are Doc 02's budget figures, because no real calls were made. Track A is not built, so Doc 11's 1.8 ms is an unmeasured budget and is not included. Krisp is mocked (FR-10). One loaded laptop.

Both runs below use `gemini-3.5-flash` with implicit caching, `saaras:v3-realtime`, the full header, a 0.2 s VAD stop and Silero plus Smart Turn. P50 / P95 in milliseconds. These are the runs made after the harness corrections.

| Stage | Sarvam TTS, n = 103 | Cartesia TTS (FR-08), n = 101 |
| :--- | ---: | ---: |
| `T_vad`, voice end to turn complete | 338 / 3,266 | 358 / 3,266 |
| `T_asr_final` | 150 / 266 | 140 / 264 |
| `T_llm_ttft` | 677 / 1,009 | 590 / 965 |
| `T_header` | 834 / 1,186 | 755 / 1,075 |
| `T_first_clause` | 872 / 1,187 | 813 / 1,217 |
| `T_verify` | 0.3 / 0.9 | 0.3 / 4.6 |
| `T_tts_ttfb` | 231 / 406 | 81 / 135 (unverified, see below) |
| **Total, voice end to first audio** | **1,963 / 4,605** | **1,649 / 4,375** |
| Total plus assumed phone legs | 2,035 / 4,712 | 1,720 / 4,482 |
| Total when Smart Turn ended the turn | 1,651 / 2,152 (n = 61) | 1,403 / 2,491 (n = 59) |
| Total when the silence fallback ended it | 4,423 / 4,864 (n = 42) | 4,161 / 4,484 (n = 42) |
| Turn complete to first audio | 1,305 / 1,840 | 1,036 / 1,531 |

`T_llm_ttft`, `T_header` and `T_first_clause` run from the same start, so they overlap. Stage percentiles do not add up to the total (SC-058).

**Estimate, not a measurement:** from a Mumbai host, with one measured round trip taken off each network hop, the Sarvam total is 1,896 / 4,537 ms, or 1,968 / 4,644 ms with the assumed phone legs.

**Cartesia timing is unverified.** The measured first-audio time of 81 ms is below the 120 ms round trip measured to the same host, which should not be possible. The cause is not known. Cartesia is not a production path (FR-08), so no decision rests on it.

What this shows:
- The LLM dominates. Doc 02 budgets 190 ms for the first token, and measured P50 is 677 ms.
- The verifier is not the problem: 0.3 ms.
- The silence fallback drives the P95. When Smart Turn does not call the turn finished, the turn takes about 3.2 s to end instead of about 0.3 s.
- The fallback hits Telugu and Tenglish hardest: 79.5% and 84.7% of turns, against 20.7% for English, 28.6% for Hindi and 7.6% for Hinglish (593 turns across the runs).

### Model and header comparisons

These runs came before the harness corrections, so only their LLM stages are comparable.

Models alternating turn by turn (P50 / P95 ms):

| | `gemini-3.5-flash-lite` | `gemini-3.5-flash` |
| :--- | ---: | ---: |
| `T_llm_ttft` | 811 / 18,157 | 609 / 836 |
| `T_first_clause` | 1,092 / 18,810 | 815 / 1,044 |
| First token over 2 s | 36 of 103 turns | 0 of 103 turns |
| Verifier blocked | 13.6% | 5.8% |

Shortening the header to claims only (first token to end of header, P50 / P95 ms):

| | Full header | Claims only | Saved at P50 |
| :--- | ---: | ---: | ---: |
| `gemini-3.5-flash-lite` | 154 / 366 | 114 / 304 | 40 |
| `gemini-3.5-flash` | 131 / 244 | 112 / 244 | 19 |

The two headers ran in different time windows. In the claims-only `gemini-3.5-flash` run, 22 of 104 turns failed with HTTP 429 on the on-demand quota.

### Turn detection (E-06, Smart Turn, Krisp mocked)

At a 0.2 s stop, 20 cases per language, half of them unfinished sentences:

| Language | Accuracy | Finished sentences recognised | Unfinished sentences held |
| :--- | ---: | ---: | ---: |
| `en-IN` | 85% | 9 of 10 | 8 of 10 |
| `hi-IN` | 80% | 8 of 10 | 8 of 10 |
| Hinglish | 75% | 10 of 10 | 5 of 10 |
| `te-IN` | 60% | 2 of 10 | 10 of 10 |
| Tenglish | 60% | 3 of 10 | 9 of 10 |

Silero alone, with no Smart Turn, ended every unfinished sentence early at silence windows of 0.3, 0.4 and 0.5 s (100% false endpoints). `analyze_results.py` also gives the 0.15 s and 0.1 s stops.

### Verifier on real model output

Across all S3 runs, on the 619 turns where the model answered, the verifier blocked 54 (8.7%), and 50 of those were turns where a straight answer was expected. Those callers would hear the safe script. A further 23 turns failed because the model call itself failed, 22 of them with HTTP 429. Block reasons: `DATE_NOT_DECLARED` 15, `QUALIFIER_ON_FULL_RANGE` 10, `EMPTY_HEADER` 10, `CALLER_ITEM_NOT_CITED` 5, `BAD_FACT_CLAIMS` 5, `ASSERTION_ON_ESCALATION` 4, `HOURS_NOT_IN_MAP` 2, `NEAR_MISS` 2, `ITEM_UNKNOWN` 1.

The same 619 turns replayed through the fixed verifier: 46 blocked, down from 54, and 451 passed, up from 447. 20 turns stopped being blocked. 12 turns that used to pass now block as `BARE_PRICE_NO_ITEM`, wrongly, because the item's spelling is not in the test fixture's lexicon (SC-275). Of the other 34 blocks, 13 are the model's own errors, and 21 are true speech under a header the prompt should correct (SC-277). Script and results: `engineering/spikes/s1-verifier-replay/`.

After the second round of fixes (fail closed), the first-clause replay is unchanged at 46 blocked. Every clause of the same answers, split by the real chunker, gives 1,338 clauses. Blocks across all clauses went from 147 to 168: 39 new, and 18 correct denials that now pass. 46 of the blocked clauses, in 37 of the 127 policy turns, are ordinary follow-ups after a correct answer. They need per-turn state from the Wave 1 turn loop (SC-287).

### Options, estimated from the measured turns, not measured

On the 61 turns of the Sarvam run where Smart Turn ended the turn (P50 / P95 ms):

| Option | Estimated total |
| :--- | ---: |
| Today, measured | 1,651 / 2,152 |
| Text streamed to TTS, playback gated on the verifier | 1,640 / 2,152 |
| Pre-synthesized verified opener instead of the first clause | 1,378 / 1,916 |
| LLM started on a partial at VAD stop | 1,397 / 1,802 |
| Speculative start and short opener together | 1,104 / 1,425 |
| Cached filler audio starts (hides the wait, a judgement) | 319 / 350 |

No option reaches 655 ms for the real answer.

### Not measured

- `saaras:v4`: its run stopped at 86 of 104 turns with no summary, and FR-19 dropped the repeat.
- The 8 kHz against 16 kHz Smart Turn check is unfinished.
- The 0.15 s and 0.1 s VAD stops were tested for turn detection only, not through the full pipeline.
- Real phone legs, Krisp and the Track A normalizer.
- Barge-in and ducking (P0-S5): moved to Wave 1 by FR-19.

## Gemini in `asia-south1` (P0-S2)

1,200 requests on 2026-11-08, one at a time with a 0.5 second gap, synthetic text only, prefix about 7,800 tokens, `thinkingLevel: MINIMAL`, on-demand. 1,197 succeeded. Measured from this computer, in milliseconds. Raw data: `engineering/spikes/s2-llm-benchmark/results/`.

| Model | Cache mode | n | First token P50 / P95 | Control header ready P50 / P95 | First clause ready P50 / P95 | Header valid | Cost per turn (₹) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `gemini-3.5-flash-lite` | none | 199 | 452 / 2,008 | 626 / 2,373 | 652 / 2,373 | 97.49% | 0.274 |
| `gemini-3.5-flash-lite` | implicit | 199 | 497 / 4,536 | 654 / 4,708 | 713 / 4,708 | 99.50% | 0.160 |
| `gemini-3.5-flash-lite` | explicit | 200 | 529 / 2,350 | 707 / 2,603 | 735 / 2,603 | 98.50% | 0.045 |
| `gemini-3.5-flash` | none | 200 | 646 / 915 | 819 / 1,216 | 866 / 1,271 | 98.00% | 1.339 |
| `gemini-3.5-flash` | implicit | 200 | 647 / 1,054 | 807 / 1,128 | 851 / 1,240 | 96.50% | 0.480 |
| `gemini-3.5-flash` | explicit | 199 | 719 / 2,341 | 878 / 2,453 | 950 / 2,607 | 97.99% | 0.196 |

Cost is at list price and ₹98.85 per USD (RBI rate plus 5%), and excludes explicit cache creation and storage.

What this shows:
- Doc 02 budgets 190 ms P50 for the LLM's first token. Measured P50 is 452 to 719 ms.
- The time to the first clause is 652 to 950 ms P50, which is the whole 655 ms target for this one stage.
- The control header adds about 152 ms after the first token at the median (mean 167 ms, n = 1,197).
- Caching saves money and does not reduce latency.
- Slow bursts drove the P95 values, on a quiet machine. The two models ran in different time windows, so the tail comparison is not clean. P0-S3 alternates them turn by turn.
- `gemini-2.5-flash` returned 404 from `asia-south1`.
- No response shows where the processing happened (SC-132 stays open).

## Network from this computer to `asia-south1` (P0-S2)

n = 120, spread through the run, on the faster connection.

| Step | P50 ms | P95 ms |
| :--- | ---: | ---: |
| TCP connect (one round trip) | 44.8 | 123.7 |
| TLS handshake | 67.2 | 96.5 |
| TCP plus TLS | 116.1 | 205.3 |

## Zero-Guess Verifier (P0-S1)

12 typical clauses, header re-validated on every run, on this computer. Doc 03's target is under 0.5 ms.

| Condition | Runs | P50 | P95 |
| :--- | ---: | ---: | ---: |
| Fresh processes at full speed, median of 8 | 2,400 each | 113 µs | 244 µs |
| Sustained load | 100,000 | 309 to 395 µs | 719 to 889 µs |

P50 meets the target in every run. P95 meets it only at full processor speed. The production verdict needs the production machine type (SC-230).

After the Red-Team fixes (P0-S1-F1), 100,000 runs with a Docker stack and another agent running: P50 187 to 257 µs, P95 440 to 612 µs. The fixes added 47 to 70 µs at P50 and 63 to 102 µs at P95. The final code was never measured at full speed.

After the second round of fixes, 100,000 runs: P50 175 µs, P95 340 µs, P99 483 µs. In a direct comparison that round added about 11 µs at P50 and 43 µs at P95.

## Pulse reservation (P0-B3)

`reserve_pulse.lua`, n = 10,000, local only: Windows host through Docker Desktop, including Python client time.

| Engine | P50 | P95 |
| :--- | ---: | ---: |
| Redis 7.2.17 | 786 µs | 1,336 µs |
| Valkey 7.2.15 | 760 µs | 1,418 µs |

Concurrent races on one pulse's worth of balance: 400 rounds of 20 and 25 simultaneous reservations across both engines, 0 failures, 0 overdrafts.

## Local stack memory (P0-B1)

| Stack | Total at start | Largest container |
| :--- | ---: | :--- |
| `data` | 48.3 MiB | PostgreSQL 27.5 MiB |
| `media` | 55.7 MiB | LiveKit 17.1 MiB, later 20.2 MiB |

## Phase 0 test spending

₹860.91 of the ₹2,500 cap (S2 ₹506.32, S3 ₹354.60), at list prices with a 5% exchange-rate margin. Google's own billing report is the real figure. Every call is listed in `engineering/spikes/spend-ledger.csv`.
