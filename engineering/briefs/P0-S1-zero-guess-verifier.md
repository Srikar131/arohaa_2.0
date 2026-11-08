# P0-S1: Zero-Guess Verifier and number normalizer

**Owner:** Role 02 (Senior AI Engineer)
**Read:** Docs 02, 03, 07, 11, 13; `engineering/spec-corrections.md` (FR-03, FR-12, SC-003, SC-029 to SC-038, SC-056, SC-060 to SC-068, and SC-143, which makes native script the primary form the LLM writes, so native script is the first case to handle and Roman script the second); `packages/shared-schemas/json/control-header.v2.json` and `compiled-maps.v2.json`
**May change:** `apps/voice-orchestrator/pipeline/zero_guess_verifier.py`, `apps/voice-orchestrator/pipeline/number_normalizer.py`, `apps/voice-orchestrator/pipeline/restricted_lexicon.py`, `apps/voice-orchestrator/tests/`, `engineering/designs/zero-guess-verifier.md`
**Contracts are read-only.** If the header or maps cannot express a rule, stop and tell the Chief Architect.

## Goal

The deterministic check that stands between the LLM and the speaker. It is the product's core guarantee, and the riskiest assumption after latency: that nothing unverified can be spoken. Build it completely, not as a demo, because the Red-Team Reviewer will attack it directly.

Write a short design first: goal, constraints, rejected alternatives, failure modes, test plan, rollback.

## Interface

```
verify(header_line: str, clause: str, maps: CompiledMaps, session: SessionFacts, context: VerifyContext) -> VerifyResult
```

`VerifyContext` holds the caller's last turn text, the current IST time and the call language. `VerifyResult` is either pass, or block with a machine-readable reason (`BLOCKED_PRICE`, `BLOCKED_ORPHAN_NUMBER`, `BLOCKED_POLICY`, `BLOCKED_HOURS`, `BLOCKED_HEADER_INVALID`) and the offending span. No network or disk access once the maps are loaded.

## Rules

Everything in SC-029 to SC-038, including:

1. **Header.** Valid JSON against the schema, at most 512 bytes, otherwise blocked.
2. **Number normalizer** (`number_normalizer.py`). Finds every numeric expression in a clause and returns its value, span and kind (currency, percent, clock time, duration, date, phone, count, unknown). It handles digits with Indian grouping, Devanagari and Telugu digits, and number words in `en-IN`, `hi-IN`, `te-IN`, Tenglish and Hinglish, in native and Roman script. It must cover compounds and Indian forms, for example "five hundred", "twenty-four hundred", "paanch sau", "pandrah sau", "dedh hazaar", "dhai hazaar", "saadhe teen sau", "sava do sau", "paune teen sau", "aidu vandalu", "rendu vela naluguvandala", lakh and crore. Build the tables from authoritative language references, and include common spelling variants.
3. **Fail closed.** A token that looks numeric but cannot be parsed blocks the clause. That includes near-misses of number words (a deterministic edit-distance check) and approximations such as "do-teen sau" or "around five thousand". A short per-language idiom allow-list ("ek minute", "okka nimisham", "one moment") is the only exception.
4. **Price checks** (Doc 03 layer 2 and SC-031, SC-034). Every currency number must appear in a header claim whose item holds that price. Ranges follow SC-031. A number near a named item must belong to that item. If the caller's last turn named an item, a price claim must cite that item. Item matching uses `item_lexicon`.
5. **Orphans.** Any number, percent or time not declared in the header or a typed fact blocks the clause. Percent discounts follow `max_discount_pct` and the bargaining policy.
6. **Policy.** Header claims must equal `policy_claim_map`. Restricted words (parking, insurance, discount, home visit, free, credit or udhaar) in every launch language, native and Roman script, need a declared claim, unless the status is `ESCALATE`. SC-037 and SC-038 apply.
7. **Hours, durations, dates, addresses, callback promises, phone numbers:** SC-029 and SC-032. Phrases saying the business is open or closed need an hours claim checked against `hours_map` and the current IST time.

## Acceptance tests (paste real output)

Run with `uv run --python 3.12`. Keep test data synthetic.

1. Every mandatory case: ₹500 quoted for Root Canal blocked; "Is parking free?" handled per SC-037 and SC-038; an unverified boolean blocked.
2. Number words: a table of at least 300 hand-checked cases across the 5 language modes, including every example in Rule 2. A property test that generates integers from 0 to 99,99,999, renders them into words in `en-IN`, `hi-IN` and `te-IN`, and asserts the normalizer recovers the value.
3. Range prices, durations, dates, addresses, callback times, and operating hours: at least 10 pass and 10 block cases each.
4. Restricted words in every launch language and script: at least 10 cases per language mode.
5. Malformed or oversized headers, an empty header, a header with unknown fields: all blocked.
6. Cross-item lying: right number on the wrong item, item named in Telugu or Devanagari script, item named only by synonym.
7. False-positive check: at least 50 realistic harmless clauses in the 5 language modes must pass, including greetings and the Doc 06 disclosure scripts.
8. **Performance:** P50 and P95 of `verify` over at least 100,000 runs on typical clauses, on this computer. Doc 03 targets under 0.5 ms. Report the real number. If it misses, say so and do not change the target.

Commit in small commits with clear messages and no AI attribution.
