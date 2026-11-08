# Design: Zero-Guess Verifier and number normalizer (P0-S1)

Owner: Role 02. Status: implemented in Phase 0 against draft contracts. Governing text: Doc 03 §4, `engineering/spec-corrections.md` (FR-03, FR-12, SC-003, SC-029 to SC-038, SC-056, SC-060 to SC-068, SC-143).

## 1. Goal

Stand between the LLM and the speaker. A clause reaches TTS only if every price, percent, time, duration, date, address digit and phone number in it, and every restricted policy mention in it, is backed by the header the LLM emitted, by the tenant's compiled maps, and by typed session facts. Anything else is blocked, fail-closed, with a machine-readable reason and the offending span.

## 2. Constraints

- Interface fixed by the brief: `verify(header_line, clause, maps, session, context) -> VerifyResult`.
- In-process and synchronous: no network or disk once `CompiledMaps` is loaded (SC-035). Standard library only at run time.
- Native script first (SC-143): Telugu and Devanagari number words, digits and policy words are the primary case, Roman Telugu and Roman Hindi second.
- Launch languages only (FR-12): `en-IN`, `hi-IN`, `te-IN`, Tenglish, Hinglish. Tamil and the other ingestion languages are out of scope for the speech path.
- Contracts are read-only: `control-header.v2.json`, `compiled-maps.v2.json`.
- Latency target from Doc 03: under 0.5 ms per `verify` call on CPython 3.12. A hypothesis until measured; see the measurement below.

## 3. Structure

| Module | Responsibility |
| :--- | :--- |
| `number_normalizer.py` | Tokenise the clause and return every numeric expression with value, span and kind (currency, percent, clock time, duration, date, phone, count, unknown). Fails closed to `unknown` on anything that looks numeric but does not parse. |
| `restricted_lexicon.py` | Word lists and matching for the six restricted categories, polarity (affirmative, negative, deferred), hours phrases and callback cues, in every language and script. |
| `zero_guess_verifier.py` | Header parsing and validation, in-memory `CompiledMaps` and `SessionFacts`, the checks of Doc 03 §4 as corrected, and the `VerifyResult`. |

The verifier never rewrites a clause. On a block the orchestrator aborts the chunk and plays the safe escalation script (Doc 03:139).

## 4. Rejected alternatives

| Alternative | Why rejected |
| :--- | :--- |
| Calling Redis or PostgreSQL for the maps (Doc 03:132) | Network call in the speech path. SC-035 rules it out; the snapshot is loaded at call start. |
| Flat allow-list of permitted numbers | Doc 03:9 forbids it, and it cannot catch a right number on the wrong item. |
| An LLM or ML model to judge the clause | Not deterministic, not sub-millisecond, and it is the thing being guarded. |
| `jsonschema` on the live path | Pure-Python validation adds tens of microseconds per call and a run-time dependency. A strict hand-written validator is used instead, with a differential test that runs both against the real contract files. |
| Fail-open on unknown tokens | Doc 03 §4 and SC-030 require fail-closed; a word that looks like a number but does not parse blocks the clause. |

## 5. Rules implemented, by reason code

- `BLOCKED_HEADER_INVALID`: absent, not one line, over 512 bytes including the newline, invalid JSON, duplicate keys, schema violation (SC-036, SC-135).
- `BLOCKED_PRICE`: a currency number with no claim whose item holds that price; a number near a named item that does not belong to it; a caller-named item not cited; range rules of SC-031; cross-item swap (Doc 03:133, SC-034).
- `BLOCKED_ORPHAN_NUMBER`: any percent, clock time, duration, date, phone, count or unparseable number-like token not declared in the header or a cited typed fact (Doc 03:135, SC-030, SC-032, SC-003).
- `BLOCKED_POLICY`: a header policy claim not equal to the map; a restricted word without a declared claim (unless status is `ESCALATE`, SC-037); `UNSPECIFIED_ESCALATE` not escalated; "free" without its own key or price zero (SC-038); a percent over `max_discount_pct`.
- `BLOCKED_HOURS`: an hours claim the map or the current IST time contradicts, an open-or-closed statement without an hours claim (SC-029).

## 6. Number handling

Numbers are found in every language regardless of the call language, because callers and the LLM code-switch. Composition covers Indian forms: lakh and crore, "twenty-four hundred", "pandrah sau", `dedh`, `dhai`, `saadhe`, `sava`, `paune`, Telugu `-న్నర`, sandhi hundreds such as రెండొందలు and fused forms such as నాలుగువందల. A run of adjacent numbers that do not compose is a digit read-out if long enough, otherwise a block ("do-teen sau", "ten fifteen minutes"). Near-misses are caught with a deletion-index edit-distance check that runs in microseconds. Approximation cues ("around", "lagbhag", "దాదాపు") beside a number block. A short per-language idiom list ("ek minute", "okka nimisham", "one moment") is the only exception (SC-032).

## 7. Failure modes and safe behaviour

| Failure | Behaviour |
| :--- | :--- |
| Maps fail contract validation at load | `CompiledMaps.from_dict` raises; the caller must not start a verified call. |
| Header missing, malformed or oversized | Block. |
| Clause longer than 4,096 characters | Block, because the latency bound cannot be held. |
| Word the normalizer does not know that is close to a number word | Block. |
| A restricted synonym not in the lexicon | Not detected deterministically. This is the same open-paraphrase case Doc 03 layer 3 assigns to probabilistic QA, recorded as a known limit. |

## 8. Test plan

Pytest under `apps/voice-orchestrator/tests/`. Hand-checked number table (at least 300 cases, 5 language modes) and a Hypothesis property test rendering integers from 0 to 99,99,999 in `en-IN`, `hi-IN` and `te-IN` words. Parametrized pass and block cases for ranges, durations, dates, addresses, callback times and hours (at least 10 each). Restricted words in every language and script. Malformed-header cases, cross-item lying, 50-plus harmless clauses including Doc 06 scripts, and a performance test of at least 100,000 `verify` runs reporting real P50 and P95.

## 9. Rollback

The verifier ships as three modules with no shared state, behind the existing call path. The rollback is to deploy the previous artifact, which plays the safe escalation script on every turn (the circuit-breaker behaviour of Doc 03:139). Dynamic changes to lexicons happen by adding entries and adding a test case, reviewed like any other change.

## 10. Contract gaps recorded for the Chief Architect

Recorded here and in the task report because they need a ruling outside this module:

1. `compiled-maps.v2.json` has no `bargaining_policy`; `max_discount_pct == 0` is treated as `ZERO_DISCOUNT`, and the compiler must guarantee the two agree.
2. The header cannot state a discount percent. Interim reading: `policy_claims.max_discount_pct` true or false means "a discount is offered / not offered", matched against map value above zero or zero; any spoken percent must be at most `max_discount_pct`.
3. "Free" needs a policy key of its own (SC-038). There is no reserved name; the verifier requires a key containing the token `free`.
4. `fact_map` has no reserved key names. The compiler must emit the callback SLA as a `DURATION_MINUTES` fact whose key contains `callback`, and the address as an `ADDRESS` fact.
5. `item_lexicon` must carry add-on names under their `addon_id` so a price near an add-on binds to the add-on, not the parent.
6. The contracts' relative `$ref` values (`common.v1.json#/...`) resolve against each schema's own `$id`, which yields a path that does not match `common.v1.json`'s `$id` (`.../control-header/common.v1.json` against `.../common/v1.json`). The differential test registers the file under both URIs; a generic resolver would fail.
7. Clause chunking must not split a range quote at a comma (Doc 02:85 lists the comma as a boundary, SC-056 keeps numbers whole but not number pairs). Under SC-031 a bound spoken alone without a "from" or "up to" qualifier blocks, so "Root canal ₹4,500" and "₹6,500 varaku" arriving as separate clauses block on the first.

## 11. Measured results (2026-11-08, this computer, 8 GB, CPython 3.12)

`verify` over 100,000 runs on 12 typical clauses, single process, with the header re-validated every run (the conservative case). Doc 03 targets under 0.5 ms.

| Run | P50 | P95 | P99 |
| :--- | :--- | :--- | :--- |
| Isolated, run 1 | 108.4 µs | 234.2 µs | 348.9 µs |
| Isolated, run 2 | 90.7 µs | 146.7 µs | 219.9 µs |
| Isolated, run 3 | 91.1 µs | 144.9 µs | 219.6 µs |
| Inside the full test suite | 92.8 µs | 144.5 µs | 203.2 µs |

The first isolated run is the slowest of the set each time, which points at start-up effects on a loaded machine. In a run where the whole suite ran first and free memory was below 800 MB (before an optimization pre-filter on the phrase indexes), the same measurement inside the suite showed P95 540.8 µs; numbers depend on machine load. The target was met in every run after the pre-filter, but production headroom on a shared worker is not measured here.
