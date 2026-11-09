# Measurements

Real numbers from Phase 0. Every latency and cost figure in the documents is a hypothesis until it appears here. Each result states where and how it was measured.

Machine: 8 GB Windows laptop, usually under memory pressure. Results from this computer are not production results.

## End-of-speech to first spoken clause

Not measured yet. Filled in by P0-S3.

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
- The control header adds about 173 ms after the first token.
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

₹506.32 of the ₹2,500 cap, at list prices with a 5% exchange-rate margin. Google's own billing report is the real figure. Every call is listed in `engineering/spikes/spend-ledger.csv`.
