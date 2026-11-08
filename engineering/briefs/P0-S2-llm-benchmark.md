# P0-S2: Gemini benchmark in `asia-south1`

**Owner:** Role 02 (Senior AI Engineer)
**Read:** `engineering/vendor-check/01-llm-vertex.md` in full; Docs 02, 03, 05; `engineering/spec-corrections.md` (FR-02, FR-11, SC-001, SC-130 to SC-138, SC-143); `packages/shared-schemas/json/control-header.v2.json`
**May change:** `engineering/spikes/common/`, `engineering/spikes/s2-llm-benchmark/`, `engineering/spikes/spend-ledger.csv`
**Depends on:** the founder's keys in `.env.local` and `.secrets/gcp-vertex.json` (never print them), and P0-S1 if available
**Spending:** real money, under FR-11. See the rules below.

## Goal

Decide which Gemini model we can actually use from India, and measure the part of the latency budget Doc 02 left out: the time from sending the prompt to having the whole control header and the first spoken clause.

## Spend rules (hard)

Build `engineering/spikes/common/spend_guard.py` first. It is shared by all live spikes.
- Before every paid call, it estimates the cost from official list prices and the token, second or character count. If the Phase 0 running total plus that estimate would exceed **₹2,000**, it refuses the call and the spike stops. The founder's hard cap is ₹2,500, and the difference is margin for estimation error.
- After every call it appends a row to `engineering/spikes/spend-ledger.csv` (time, vendor, model, units, estimated INR, running total), using actual usage from the response.
- Convert USD at ₹95 per USD unless `engineering/vendor-check/06-infra-cost.md` gives an official rate, in which case use that rate plus 5%.
- S2's own limit is ₹800 of the total.

## What to run

**Probe first (one call each):** `gemini-3.5-flash-lite`, `gemini-3.5-flash`, and `gemini-2.5-flash` as a control. Only `asia-south1` regional hostnames. Record status, response headers that indicate serving location if any, `usageMetadata.trafficType`, and any error text. If on-demand is refused for a model, record it, skip that model, and report. Do not switch endpoint, region, or consumption option to get around a refusal.

**Benchmark.** A synthetic clinic Fact-Graph compiled to a prompt prefix of about 8,000 tokens (Doc 05's figure, and above the 4,096-token cache minimum) with the header protocol in the system instruction. Synthetic conversations in `te-IN`, `hi-IN`, `en-IN`, Tenglish and Hinglish, covering price questions, policy questions, hours, small talk and unknown questions that should escalate. Telugu and Hindi words in native script (SC-143). `thinkingLevel: MINIMAL` set explicitly. SDK retries off. Use `streamGenerateContent`.

For each model, in three cache modes (no cache hit, by salting the prefix; implicit caching; explicit cache with a short TTL, deleted at the end):
- `T_llm_ttft`: request sent to first text chunk.
- `T_header`: request sent to first newline received.
- `T_first_clause`: request sent to first clause boundary after the header (use the boundary rules in Doc 02:85 and SC-056).
- Header compliance rate, valid JSON against the schema on the first line.
- Tokens: prompt, cached, output, thinking. Cost per turn.
- Whether a text-only history with no thought signature and a truncated last assistant turn works (this settles a documentation conflict in P0-V1 Q5).

Sample size: at least 200 turns per model and cache mode where the budget allows, spread across the 5 language modes. Keep a little time between requests so we do not test our own burst behaviour, and report the concurrency used.

**Network offset, kept separate (FR-11).** At least 100 TCP plus TLS connect-time measurements to the `asia-south1` host, spread through the run. Report it as its own number. Report "measured from this computer" as the primary result, and "server-side estimate" (measured minus one round trip) as a clearly labelled secondary.

## Acceptance tests (paste real output)

1. The probe results for each model, unedited.
2. A results table: model, cache mode, n, P50 and P95 of each stage, compliance rate, cost per turn.
3. Raw per-turn results as JSON in `engineering/spikes/s2-llm-benchmark/results/` (no secrets; content is synthetic).
4. The spend ledger and its final total.
5. A recommendation for ADR-002 with reasons. The Chief Architect decides.

Commit in small commits with clear messages and no AI attribution. Never commit `.env.local`, `.secrets/` or anything containing a key.
