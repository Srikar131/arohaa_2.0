# Design: Zero-Guess Verifier and number normalizer (P0-S1)

Owner: Role 02. Status: implemented in Phase 0 against draft contracts, revised for the Red-Team findings (section 13). Governing text: Doc 03 §4, `engineering/spec-corrections.md` (FR-03, FR-12, FR-31, SC-003, SC-029 to SC-038, SC-056, SC-060 to SC-068, SC-143, SC-220 to SC-225, SC-244 to SC-262).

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
- `BLOCKED_PRICE`: a currency number with no claim whose item holds that price; a number attached to a named item anywhere in the clause that is not that item's own cited price; a bare price with no item in the clause, the caller's turn or the recent turns; range rules of SC-031; cross-item swap (Doc 03:133, SC-034, SC-247, SC-256, SC-258).
- `BLOCKED_ORPHAN_NUMBER`: any clock time, duration, date, phone, address number, count or unparseable number-like token not declared in the header or a cited typed fact, and any percentage not declared in `discount_claims`; a location claim without `FACT.address` or with a place not in it (Doc 03:135, SC-030, SC-032, SC-003, SC-222, SC-251, SC-259, SC-260).
- `BLOCKED_POLICY`: a header policy claim not equal to the map; a restricted word without a declared claim (unless status is `ESCALATE`, SC-037); `UNSPECIFIED_ESCALATE` not escalated; "free" without a true key containing the word `free` for its own subject or a price of zero on the cited item (SC-038, SC-221, SC-254); a discount claim outside `ALLOW_UP_TO_X_PCT`, over `max_discount_pct`, or on a non-negotiable item (SC-220, SC-222); a caller's policy question answered without the right key, or a bare yes or no the map does not support (SC-244, FR-31).
- `BLOCKED_HOURS`: an hours claim the map or the current IST time contradicts, an open-or-closed statement without an hours claim (SC-029), a "right now" statement or a present-tense "we are open" without a `today` claim (SC-224, SC-249), a spoken open-close span that is not one window of the day, a time spoken in the wrong role (SC-249, FR-31).

A restricted term can carry its own "no". `offer ledu` and `offer nahi` are read as denials, exactly as `discount ledu` is, so a correct denial passes when `max_discount_pct` is declared false and blocks when a discount exists. The exceptions are terms where the "no" is the claim: every "free" term (`charge ledu`, `no charge`) and `no cost emi`. Reading those as denials would let an unbacked promise through, because a denial passes when the business says it is not free. `test_term_negation.py` lists all 24 such terms, so a new one has to be classified.

## 6. Number handling

Numbers are found in every language regardless of the call language, because callers and the LLM code-switch. Composition covers Indian forms: lakh and crore, "twenty-four hundred", "pandrah sau", `dedh`, `dhai`, `saadhe`, `sava`, `paune`, Telugu `-న్నర`, sandhi hundreds such as రెండొందలు and fused forms such as నాలుగువందల, and spoken decimals such as "one point two lakh". A run of adjacent numbers that do not compose is a digit read-out if long enough, otherwise a block ("do-teen sau", "ten fifteen minutes"). Near-misses are caught with a deletion-index edit-distance check that runs in microseconds, with a reviewed stoplist of ordinary words such as `until` (SC-252). Approximation cues ("around", "lagbhag", "దాదాపు") beside a number block. A short per-language idiom list ("ek minute", "okka nimisham", "one moment") is the only exception, and it covers hold-on phrases only: a duration or callback cue in the clause overrides it (SC-032, SC-250). The "hundred percent" idiom is handled the same way and turns off when a discount word is next to it (FR-31).

`sava` or `paune` directly before a unit means one and a quarter or three quarters ("सवा घंटा" is 75 minutes, "पौने घंटा" is 45). "2 hours 30 minutes" is one duration. "पांच बजकर दस मिनट" is the clock time 5:10. In Telugu "ఆరు గంటలు పది నిమిషాలు" can mean either 6 hours 10 minutes or 6:10, so it is read as a duration that may also be declared as that clock time. Section 12 records how the tables were checked against public references.

## 7. Failure modes and safe behaviour

| Failure | Behaviour |
| :--- | :--- |
| Maps fail contract validation at load | `CompiledMaps.from_dict` raises; the caller must not start a verified call. |
| Header missing, malformed or oversized | Block. |
| Clause longer than 4,096 characters | Block, because the latency bound cannot be held. |
| Word the normalizer does not know that is close to a number word | Block. |
| A number word in a spelling the tables do not have, under 5 letters or beyond the edit limit of every table form | Read as an ordinary word and passes. Not detected deterministically; recorded as a known limit. |
| A restricted synonym not in the lexicon | Not detected deterministically. This is the same open-paraphrase case Doc 03 layer 3 assigns to probabilistic QA, recorded as a known limit. |
| An item name in a spelling the compiled lexicon does not hold | Not recognised, so a price beside it is a bare price and blocks (SC-256). SC-253 gives spelling generation to the compiler (S1-14). See section 13. |
| Caller's turn in a script the lexicons do not cover | Restricted-term and item detection read as nothing named; the anaphora and caller-item checks do not apply. Recorded as a known limit. |

## 8. Test plan

Pytest under `apps/voice-orchestrator/tests/`. Hand-checked number table (at least 300 cases, 5 language modes) and a Hypothesis property test rendering integers from 0 to 99,99,999 in `en-IN`, `hi-IN` and `te-IN` words. Parametrized pass and block cases for ranges, durations, dates, addresses, callback times and hours (at least 10 each). Restricted words in every language and script. Malformed-header cases, cross-item lying, 50-plus harmless clauses including Doc 06 scripts, and a performance test of at least 100,000 `verify` runs reporting real P50 and P95. `test_contract_rulings.py` covers SC-220 to SC-224. `test_number_sources.py` asserts that every form transcribed from a public reference parses to the value that reference gives, that ordinary words do not become near-misses of the larger tables, and that no number word means two different numbers. `test_red_team_rulings.py` covers SC-244 to SC-262 and the three points of FR-31, with a pass case beside each block case so that a wrong block fails as loudly as a wrong pass. `tests/adversarial/` belongs to the Red-Team and is not changed here.

## 9. Rollback

The verifier ships as three modules with no shared state, behind the existing call path. The rollback is to deploy the previous artifact, which plays the safe escalation script on every turn (the circuit-breaker behaviour of Doc 03:139). Dynamic changes to lexicons happen by adding entries and adding a test case, reviewed like any other change.

## 10. Contract rulings and open readings

The gaps recorded here in the first version were ruled on in SC-220 to SC-225. How the verifier applies each ruling:

| Ruling | Implementation |
| :--- | :--- |
| SC-220 `bargaining_policy` required | Validated at load. A discount exists only when the policy is `ALLOW_UP_TO_X_PCT` and `max_discount_pct` is above zero. `ZERO_DISCOUNT` wins over a stray non-zero limit. |
| SC-221 "free" | Needs a declared true key containing the word `free` (matched on whole `_`-separated parts, so `freezer_available` does not count), or a zero price on the cited item. If the clause names an item beside the word, that item must be the one with the cited zero price. |
| SC-222 `discount_claims` | Every spoken percentage must equal a declared `quoted_pct`, at most `max_discount_pct`, only under `ALLOW_UP_TO_X_PCT`. The path that let a percentage match a cited `COUNT` fact is gone. Claims are checked even when the percentage is not spoken. |
| SC-223 reserved keys | The callback promise is `FACT.callback_sla_minutes` only. The loader rejects a reserved key with the wrong fact type. Add-on names are read under their `addon_id`. |
| SC-224 hours state | `state: OPEN` or `CLOSED` on `today` is about right now in IST. On any other day value, including today's weekday name or ISO date, it is about that day. |
| SC-225 range chunking | For the Role 06 chunker. The verifier still blocks a bound spoken alone without a qualifier. |

The contracts' `$id` values were also corrected, so the differential test now registers `common.v1.json` under its own `$id` only.

Four readings went beyond those rulings. The Chief Architect has since confirmed all of them:

1. **Declaring "no discount" (SC-227).** The rulings give a way to declare a percentage but not a denial. A correct "no discount" still needs a declared claim (brief rule 6), so `policy_claims.max_discount_pct: false` is accepted as that declaration when no discount is offered, and `true` when one is. Any other value blocks.
2. **Percentages that are not discounts (SC-228).** Under SC-222 every percentage must be in `discount_claims`, so "GST 18%" cannot be spoken even from a typed fact. GST rates stay blocked at launch. The AI may say taxes are extra, without a number.
3. **Non-negotiable items (SC-229).** A discount claim citing an item with `negotiable: false`, or a percentage spoken next to such an item, blocks.
4. **"Right now" statements (follows SC-224).** A phrase such as "open now" with no `state` is also checked against the clock and needs a `today` claim, so a weekday claim cannot carry it.

## 11. Measured results (2026-11-08 and 2026-11-09, this computer, 8 GB, CPython 3.12)

`verify` on 12 typical clauses, single process, with the header re-validated every run (the conservative case). Doc 03 targets under 0.5 ms. The reference loop is a fixed pure-Python loop timed between batches, outside the measured section: about 10 ms when this computer runs at full speed, higher when it slows down.

| Condition | Runs | P50 | P95 | P99 | Reference loop, median |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Final code, whole test suite, computer at full speed** | 100,000 | **94.8 µs** | **156.6 µs** | **247.6 µs** | 9.2 ms |
| Whole test suite, computer slowed under load | 100,000 | 394.7 µs | 807.6 µs | 1,030.2 µs | 35.1 ms |
| `test_performance.py` alone, run 1 | 100,000 | 355.4 µs | 825.9 µs | 1,042.2 µs | 37.1 ms |
| `test_performance.py` alone, run 2 | 100,000 | 337.9 µs | 751.4 µs | 1,001.0 µs | 31.6 ms |
| Plain Python without pytest, run 1 | 100,000 | 373.0 µs | 888.9 µs | 1,190.7 µs | 34.3 ms |
| Plain Python without pytest, run 2 | 100,000 | 308.7 µs | 719.0 µs | 964.1 µs | 30.8 ms |
| Fresh processes at full speed, median of 8 | 2,400 each | 113.1 µs | 243.9 µs | not measured | 12 ms |

**After the Red-Team fixes (`P0-S1-F1`, 2026-11-09 and 2026-11-10).** 100,000 runs each, on the same 12 typical clauses, one process at a time. A Docker stack and another agent were using this computer during every final-code row.

| Code and condition | P50 | P95 | P99 | Reference loop, median |
| :--- | :--- | :--- | :--- | :--- |
| Commit 2626453 (before the last four small code commits), whole test suite, computer at full speed | 144.9 µs | 242.4 µs | 384.7 µs | 9.3 ms |
| Final code (03e5e92), `test_performance.py` alone | 187.4 µs | 440.0 µs | 726.7 µs | 11.6 ms |
| Final code, whole test suite | 200.3 µs | 555.8 µs | 1,069.7 µs | 14.0 ms |
| Final code, `test_performance.py` alone | 257.1 µs | 612.1 µs | 1,205.3 µs | 17.5 ms |

The last row's run held one measured call of 409 seconds, which is why that test took 450 seconds. It does not change the percentiles. Each of the 12 clauses ran about 8,333 times and only that one call was slow, so it does not depend on the input. Its cause was not determined. The final code was never measured at full speed, because this computer was not quiet during the work.

The fixes did move the latency. A/B in alternating fresh processes, 24,000 runs each, 4 rounds, medians of the 4 rounds:

| Machine state and code | Before the fixes (3781336), P50 / P95 | After, P50 / P95 | Added, P50 / P95 |
| :--- | :--- | :--- | :--- |
| Full speed, commit 2626453 | 98 µs / 176 µs | 145 µs / 239 µs | 47 µs / 63 µs |
| Loaded as above, final code | 150.4 µs / 320.1 µs | 220.6 µs / 421.6 µs | 70 µs / 102 µs |

In both states the added checks cost close to half again at P50 and about a third at P95.

**After the fail-closed changes (`P0-S1-F2`, 2026-11-10, commit 739ff2f).** 100,000 runs in the whole test suite: P50 175.1 µs, P95 340.2 µs, P99 483.3 µs, reference loop median 9.7 ms. A/B in alternating fresh processes against the code before this round (e61aa8d), 24,000 runs each, 4 rounds, medians of the 4 rounds: before P50 153.7 µs and P95 267.9 µs, after P50 165.0 µs and P95 310.5 µs. The added checks cost about 11 µs at P50 and 43 µs at P95.

**Verdict against the target.** P50 is under 500 µs in every run. P95 depends on the state of this computer. Before the Red-Team fixes it was 156.6 µs at full speed (100,000 runs, P99 247.6 µs) and 719 to 889 µs when the computer was slowed under sustained load. After the fixes it was 242.4 µs at full speed, and 440.0 to 612.1 µs with a Docker stack and another agent running, which misses the target in two of those three runs.

**Why the numbers moved.** The first version measured P50 91 to 108 µs and P95 145 to 234 µs. Those runs had no reference loop, so the state of the computer at that time is not known. Three measurements show the later slowdown is the computer and not the code:

1. A timeline of 20 batches of 5,000 runs. The first four batches (the first 2 to 3 seconds) ran at P50 113 to 121 µs with the reference loop at 10 to 11 ms. Then both stepped up together, to P50 335 to 386 µs and a reference loop of 19 to 42 ms, and stayed there. The process kept 87 to 99% of a core throughout, so it was not waiting for CPU time. The ratio of P50 to the reference loop stayed between 8.5 and 12.6 in 19 of the 20 batches.
2. Plain Python and pytest gave the same numbers, so the test harness is not the cause.
3. An A/B of the code before and after the SC-220 to SC-225 work and the table additions, in alternating fresh processes (8 rounds, 2,400 runs each, inside the fast window). Median P50 was 112.5 µs before and 113.1 µs after. Median P95 was 246.1 µs before and 243.9 µs after. The follow-up added no measurable cost.

The cause of the slowdown (heat, a power limit, or the scheduler moving the process to a slower core) was not determined. One earlier run of the same code had a single 143-second stall, which is the machine pausing the process and not `verify`. It is left out of the table. Whether the target holds in production has to be measured on the production machine type.

## 12. Number-table cross-check against public references (2026-11-08)

The first version of the tables had not been checked against references. This section records that check.

**Method.** Each source's forms are transcribed in `apps/voice-orchestrator/tests/number_sources.py`. `test_number_sources.py` (1,840 test cases) asserts that every form parses to the value its source gives. The pages were read through a web-fetch tool that passes each page through a language model, so the transcripts are not byte-exact copies. Rows the tool visibly corrupted were left out. Wiktionary's category pages list words without values, so those values were assigned by hand from the numeral each word names.

**Sources.**

| Id | Source | Covers |
| :--- | :--- | :--- |
| H1 | Wikipedia, Hindustani numerals, IAST column: https://en.wikipedia.org/wiki/Hindustani_numerals | Hindi 0 to 100, thousand, lakh, crore |
| H2 | Multibhashi: https://www.multibhashi.com/hindi-numbers/ | Hindi 0 to 100 and compounds to ten crore, native and Roman |
| H3 | EngToHindi: https://engtohindi-com.pages.dev/numbers-in-hindi/ | Hindi 31 to 99, native |
| H4 | Beelinguapp: https://beelinguapp.com/blog/how-to-count-from-1-to-100-in-hindi | Hindi 1 to 99, native, and a Roman subset |
| H5 | Wiktionary, Category:Hindi cardinal numbers: https://en.wiktionary.org/wiki/Category:Hindi_cardinal_numbers | Most Hindi words and the scale words |
| H6 | Linguanaut: https://www.linguanaut.com/learn-hindi/numbers.php | Hindi 0 to 20, tens, hundred, thousand, lakh |
| H7 | nepalilanguage.org: https://nepalilanguage.org/hindi/numbers/ | Hindi 0 to 30 |
| F1 | Transparent Language grammar note: https://tplsites.s3.amazonaws.com/resources/HINin-ENGus/grammar/Fractional_Numerals.htm | Hindi fraction words |
| F2 | Awal English: https://www.awalenglish.com/awals-english-blog/adha-dedh-sawa-fraction-words-in-english/ | Hindi fraction words, with numbers and time units |
| T1 | languagesandnumbers.com: https://www.languagesandnumbers.com/how-to-count-in-telugu/en/tel/ | Telugu 0 to 20, tens, scale words, the composition rule |
| T2 | Multibhashi: https://multibhashi.com/telugu-numbers | Telugu 1 to 100 and compounds to ten crore |
| T3 | Ling App: https://ling-app.com/telugu/telugu-numbers/ | Telugu 0 to 20, tens except 50, scale words, compounds |
| T4 | Preply: https://preply.com/en/blog/numbers-in-telugu | Telugu, partial list |
| T5 | Wiktionary, Category:Telugu cardinal numbers: https://en.wiktionary.org/wiki/Category:Telugu_cardinal_numbers, and the entries for పావు and అర | Telugu words including literary forms, and fractions |
| T6 | Preply, telling the time: https://preply.com/en/blog/telling-the-time-in-telugu/ | Telugu clock and hours-and-minutes phrases |

Weaker evidence: search-result snippets from polyglotclub and sublearn (three Telugu spellings for 15, 18 and 19), and a Ling App snippet for the Telugu words for half and three quarters.

**Coverage of what the brief asked for.**

| Item | Independent sources |
| :--- | :--- |
| Hindi 0 to 99 | H1 and H2 list every number. H3 to H7 add more. |
| Hindi hundred, thousand, lakh, crore | H1, H2, H5. H6 has all but crore. |
| Hindi sava, dedh, dhai, paune, saadhe | F1 and F2. |
| Telugu 0 to 20, tens, hundred, thousand, lakh, crore | T1, T2 and T3, with T4 and T5 adding more (T3 has 50 only inside a compound). |
| Telugu 21 to 99 | T2 lists the two-part numbers. T1 gives the composition rule with one worked example (28). T3 has 21, 22, 25 and 29. T5 has most of 21 to 49 as fused words. **For 51 to 99 the second source is the rule, not a printed row.** |

**Result.** No value in the tables was wrong. Every form a source lists parses to the value that source gives. A comparison with the previous commit shows no entry removed and no entry changed in value. After the additions, none of the 822 number words means two different numbers (now guarded by a test).

Gaps the check found and closed:

1. The common Roman Telugu word `nooru` (100) was missing (T3).
2. `सवा घंटा` and `पौने घंटा` were not read as 75 and 45 minutes (F2).
3. Telugu hours-and-minutes phrases such as "ఆరు గంటలు పది నిమిషాలు" were read as two numbers (T6).

**Every form added.** 194 forms were added. 142 appear in a transcribed source. The 52 marked * appear in none: they are transliterations or same-pattern spellings of attested forms. Each means the same number as its attested sibling, so none can change a value. They are kept because removing them is the less safe choice. If all 52 were removed, 39 would still be blocked by the near-miss check. The other 13 (सुन्ना, padaru, pao, tihai, tihaai, chauthai, chauthaai, అర్ధ, అర్థ, sagamu, ardha, nuru, kharab) are too short or too far from any remaining form, so they would be read as ordinary words and a number spoken in that spelling would pass unverified. The Chief Architect can overrule this.

- Hindi, Devanagari (34, 5 not in a source): 0 सिफ़र, सुन्ना*; 1 इक; 6 छै; 15 पंदरह; 17 सत्तरह; 21 इकीस; 27 सताइस, सताईस*; 32 बतीस; 33 तेतीस; 36 छतीस; 38 अढ़तीस; 43 तैतालीस; 46 छयालिस, छयालीस*; 51 इकावन; 54 चव्वन; 57 सतावन; 67 सरसठ; 75 पचहतर, पछत्तर; 77 सतत्तर; 79 उन्नासी; 81 इकासी; 82 बिरासी; 87 सतासी; 90 नव्वे; 91 इकानवे; 92 बयानवे*; 95 पंचानवे, पंचानबे*; 97 सतानवे; 99 निनानवे.
- Hindi, Roman (86, 28 not in a source): 0 shoonya, sifr; 7 sat; 8 ath; 13 tehrah; 19 unees*; 26 chhabees; 27 sataees*; 28 atthaees; 39 unataalees; 41 ikataalees; 44 chavalees, chavaalees; 46 chhayalees; 48 adataalees; 49 unachas, unachaas; 51 ikavan; 55 pachapan; 57 satavan, sataavan*; 61 ikasaath; 62 baansath; 69 unahttar, unahattar; 71 ikahttar; 75 pachahatar; 77 satattar; 79 unnasi, unaasee; 80 assee; 81 ikasi, ikyaasee; 82 byaasi, bayaasee; 83 tiraasee; 84 chauraasee; 85 pachaasee; 86 chiyaasi, chhiyaasee; 87 satasi*, sataasi, sattaasee; 88 atthaasee*; 89 navaasee; 90 navve; 91 ikyanve, ikyaanve*, ikanve, ikyaanabe; 92 banve, baanve*, bayanve, baanabe*; 93 tiranve, tiraanve*, tiraanabe*; 94 chauranve, chauraanve*, chauraanabe; 95 pachanve, pachaanve*, pachaanabe*, panchanave*, panchaanave*, panchanbe*, panchanve*, panchaanve*, panchaanabe; 96 chhiyanve*, chhiyaanve*, chiyanve, chiyaanave, chhiyaanabe*; 97 sattanve, sattaanve*, sataanave, sattaanabe*; 98 atthanve, atthaanve*, athanve*, athaanve*, atthaanabe*; 99 ninyanve, ninyaanve*, ninyaanabe.
- Telugu, native (27, 1 not in a source): 7 సప్తము; 11 పదకుండు, పదునొకండు, ఏకాదశము; 12 పండ్రెండు, ద్వాదశము; 13 త్రయోదశము; 14 పధ్నాలుగు, చతుర్దశము; 15 పదునయిదు, పదిహైదు, పదహేను; 16 పదారు*; 17 పదియేడు; 18 పధ్ధెనిమిది, పద్ధెనిమిది, అష్టాదశము; 19 పంతొమ్మిది, పందొమ్మది; 20 ఇరువది, వింశతి; 30 ముప్పది, త్రింశత్తు; 40 నలుబది; 50 ఏబది; 70 డెబ్భై, దెబ్బై.
- Telugu, Roman (10, 3 not in a source): 5 ayedu; 7 eadu; 8 eanimidi; 11 padakundu; 15 padunayidu, padihayidu*; 16 padaru*; 19 pantommidi, pandommadi*; 20 eravai.
- Fractions (21, 12 not in a source). Hindi: तिहाई (1/3); चौथाई (1/4); पोने (less a quarter); pao* (1/4); dhaaii, dhaii* (2½); tihai*, tihaai* (1/3); chauthai*, chauthaai* (1/4); sawa, sawaa* (plus a quarter); saarhe, sarhe* (plus a half). Telugu (1/2): సగము, అర్ధము, అర్ధ*, అర్థ*, sagamu*, ardha*, artha.
- Hundreds and scale words (16, 3 not in a source): nooru, nuru* (100); శతము, शत (100); మున్నూరు (300); ఏడ్నూరు (700); తొమ్మన్నూరు (900); సహస్రము, सहस्र, सहस्त्र, सहस (1,000); laksa, laksalu, laksala* (lakh); खरब, kharab* (10¹¹).
- Bound forms that occur only inside fused words (6, from T2 and T5, not counted in the 194): ఒక (in ఒకవేల), యొకటి, యైదు, యారు, యేడు, యెనిమిది.

Not counted in the 194: the existing -న్నర generator also produced ten forms from the new Telugu unit words (for example పదకుండున్నర and సప్తమున్నర). They match only that exact word, and nobody is expected to say the literary ones.

Added with no source at all: the Telugu "at N o'clock" words (పదింటికి, ఐదింటికి, ఒంటిగంటకు, Roman `padintiki` and so on; T6 shows only గంటలకు) and the Hindi `बजकर` clock pattern.

**Not adopted.**

| Item | Why |
| :--- | :--- |
| Linguanaut Roman respellings (`no` for 9, `chey` for 6, `so` for 100, `saat` for 60) | They collide with ordinary words or with another number (`saat` is 7). |
| F2's `पौ` (Pau) for a quarter, and its `ढेढ़ दो` | Single source, and `पौ` also means dawn. `ढेढ़ दो` is a typo. |
| H1 `śūn` written as `shun`, and IAST diacritics | Neither the LLM nor speech-to-text writes these forms. |
| H4's hyphenated Roman, its corrupted row 49 Devanagari, and `tirassat` | Pronunciation guides, a corrupted row, and a form no other source has. |
| T3's script column for 21 to 29 | The tool repeated the 11 to 19 column on those rows. |
| polyglotclub's 70 ఎనభై and 80 ఎనిమిదవై | They contradict every other source (ఎనభై is 80). |
| edzym's list | Implausible forms, such as 0 పూజి and 10 పదవ. |

Literary forms from Wiktionary (ఏకాదశము, వింశతి and similar) are in the tables so they cannot slip through unread. The LLM is not expected to say them.

**Pages that could not be used.** blogs.transparent.com (504), docs.thottingal.in (redirect), iu.pressbooks.pub (403), shalusharma (empty table), avtans (image), numbersdata.com and omniglot (403), the CIIL Telugu Primer PDF (images), taj.oasis.unc.edu (500), and a UT Austin PDF that could not be read.

**What still needs a native-speaker review.** No native speaker has reviewed any of this. Web pages disagree with each other, and the transcripts are not byte-exact. Specifically:

1. Telugu 51 to 99 (second source is the rule, see above).
2. Telugu sandhi hundreds such as రెండొందలు, the -న్నర forms and fused durations. No fetched source confirms them.
3. The Telugu "at N o'clock" words (పదింటికి and the rest). No source confirms them.
4. The literary and older forms taken from Wiktionary.
5. The restricted-word lists and polarity cues in `restricted_lexicon.py`. They were outside this cross-check.
6. The spellings below, which no transcribed source lists: 278 of the 753 forms in the six value tables. 227 of them are Roman, which has no standard spelling.

| Table | Forms | In a source | Not in a source |
| :--- | :--- | :--- | :--- |
| Hindi, Devanagari | 169 | 140 | 29 |
| Hindi, Roman | 396 | 225 | 171 |
| Telugu 0 to 19, native | 47 | 41 | 6 |
| Telugu tens, native | 34 | 18 | 16 |
| Telugu 0 to 19, Roman | 69 | 38 | 31 |
| Telugu tens, Roman | 38 | 13 | 25 |

The forms not in any transcribed source, as value:form:

- Hindi, Devanagari: 0:सिफर, 0:सुन्ना, 6:छे, 18:अट्ठारह, 22:बाइस, 27:सत्ताइस, 27:सताईस, 28:अठाईस, 39:उन्तालीस, 43:तेंतालीस, 46:छयालीस, 49:उन्चास, 53:तिरेपन, 59:उन्सठ, 69:उन्हत्तर, 88:अठासी, 91:इक्यानबे, 92:बानबे, 92:बयानवे, 93:तिरानबे, 94:चौरानबे, 95:पचानबे, 95:पंचानबे, 96:छियानबे, 97:सत्तानबे, 98:अठानवे, 98:अट्ठानबे, 98:अठानबे, 99:निन्यानबे.
- Hindi, Roman: 0:sunya, 0:sifar, 6:chhah, 6:chhe, 6:cheh, 6:chhey, 11:gyara, 11:gyaara, 12:bara, 12:baara, 13:teraah, 13:tera, 14:chaudha, 14:chauda, 14:chaudaah, 15:pandra, 15:pandhra, 15:pandhrah, 16:sola, 17:satra, 17:sattrah, 18:athaarah, 18:atthara, 18:athara, 18:atthaarah, 18:aththarah, 19:unis, 19:unees, 22:baais, 23:teyis, 23:teyees, 25:pachis, 25:pachees, 25:pachhis, 26:chhabbis, 26:chhabbees, 26:chabbees, 27:sattaais, 27:sataais, 27:sataees, 28:athais, 28:athaees, 28:atthaais, 28:athaais, 29:unatis, 29:unnatis, 31:iktis, 31:iktees, 31:ikatees, 33:tetis, 33:tetees, 33:taitis, 34:chautis, 34:chaitis, 35:paitis, 35:paitees, 36:chhattis, 36:chattees, 37:saitis, 37:saitees, 38:adtis, 38:artees, 38:adatis, 39:untaalis, 39:untalees, 39:unatalis, 40:chaalis, 41:iktaalis, 41:iktaalees, 42:bayaalis, 42:byalis, 42:byaalees, 43:taintaalis, 43:tetalis, 44:chauvalis, 44:chauvaalis, 44:chavaalis, 44:chauvaalees, 44:chauvalees, 45:paintaalis, 45:paitalis, 46:chhiyalis, 46:chhiyaalis, 46:chhiyalees, 47:saintaalis, 47:saitalis, 48:adtalis, 48:adtaalis, 48:adtaalees, 49:unchaas, 51:ikyawan, 51:ikkyawan, 51:ikyaawan, 52:bawan, 52:baawan, 54:chauwan, 57:sattawan, 57:sattaawan, 57:sataavan, 58:athawan, 58:atthawan, 58:athavan, 58:atthaavan, 61:ikasath, 65:paisath, 66:chhiyasath, 69:unattar, 74:chuhattar, 79:unyaasi, 79:unyasi, 79:unaasi, 81:ikyaasi, 81:ikkyasi, 82:bayaasi, 82:byasi, 83:tiraasi, 84:chauraasi, 85:pachaasi, 86:chhiyasi, 86:chhiyaasi, 87:sattaasi, 87:satasi, 88:athaasi, 88:atthaasi, 88:atthaasee, 89:navaasi, 89:nawasi, 90:nabe, 91:ikyanave, 91:ikyanbe, 91:ikyaanve, 92:banave, 92:baanbe, 92:baanve, 92:baanabe, 93:tiranbe, 93:tiraanve, 93:tiraanabe, 94:chauranave, 94:chauranbe, 94:chauraanve, 95:pachanave, 95:pachanbe, 95:pachaanve, 95:pachaanabe, 95:panchanave, 95:panchaanave, 95:panchanbe, 95:panchanve, 95:panchaanve, 96:chhiyanave, 96:chiyanave, 96:chhiyanbe, 96:chhiyanve, 96:chhiyaanve, 96:chhiyaanabe, 97:sattaanave, 97:sattanbe, 97:sattaanve, 97:sattaanabe, 98:atthanave, 98:atthaanave, 98:athanave, 98:atthanbe, 98:atthaanve, 98:athanve, 98:athaanve, 98:atthaanabe, 99:ninyanave, 99:ninyanbe, 99:ninyaanve.
- Telugu 0 to 19, native: 1:ఒక్కటి, 1:ఒక్క, 1:ఒకే, 14:పదునాలుగు, 16:పదారు, 18:పదునెనిమిది.
- Telugu tens, native: 20:ఇరవయ్యి, 20:ఇరవయి, 30:ముప్ఫై, 30:ముప్పయి, 30:ముప్పయ్యి, 40:నలబై, 40:నలభయ్యి, 50:ఏభై, 50:ఏబై, 60:అరవయ్యి, 60:అరువై, 70:డెబ్బయి, 70:డెబ్బయ్యి, 80:ఎనబై, 80:ఎనభయ్యి, 90:తొంభయ్యి.
- Telugu 0 to 19, Roman: 0:sunnaa, 1:okadi, 1:okka, 3:moudu, 5:ayidhu, 7:yedu, 7:eedu, 8:enmidi, 8:yenimidi, 11:padhakondu, 13:padhamoodu, 13:padhamudu, 14:padnaalugu, 14:padhnaalugu, 14:padunalugu, 14:padunaalugu, 15:padhihenu, 15:padahenu, 15:padhahenu, 15:padihayidu, 16:padhaharu, 16:padahaaru, 16:padhahaaru, 16:padaru, 17:padhihedu, 17:padahedu, 18:paddhenimidi, 18:padunenimidi, 19:pandhommidi, 19:pandomidi, 19:pandommadi.
- Telugu tens, Roman: 20:iravay, 20:iravayi, 20:iruvai, 20:iravayyi, 30:muppay, 30:muppayi, 30:mupphai, 30:muppayyi, 40:nalubhai, 40:nalabhayyi, 50:ebhai, 50:ebai, 50:yaabhai, 50:yaabai, 60:aravayi, 60:aravayyi, 60:aruvai, 70:debbay, 70:debbayi, 70:debbayyi, 80:enbai, 80:enabhayyi, 90:thombhai, 90:thombai, 90:tombhayyi.

## 13. Red-Team fixes (P0-S1-F1, 2026-11-09)

The Red-Team review (`engineering/red-team/P0-part1-report.md`) failed 158 attacks and two mandatory attacks. The rulings are SC-244 to SC-262, and founder ruling FR-31 sharpens them. This section records what changed, not the rulings themselves.

### 13.1 Numbers are typed by context (FR-31.1, SC-247, SC-251)

`NumberKind` gained `ADDRESS` for door-number shapes: `8-2-293`, `8-2-293/82`, `8-2-293/82/A`, `1-98/2`, `12/A`. The tokenizer keeps the tail after a slash in one token. A three-digit last part is never read as a year, so `8-2-293` is no longer a date.

Each kind has its own check, so a fact of one kind never vouches for another:

- A number is an address number only if the words around it say so: a label before it (door, plot, flat, road, pin, and their Telugu and Hindi forms), a door-number shape, a six-digit pincode shape, or, with no item named, a place word from the cited address next to it. Address numbers are compared against the cited value's numbers in order, and each number's label must agree with that unit's label (SC-251, RT-22).
- A count beside a named item is a price claim unless it is an address number. A cited fact holding the same digits no longer rescues it (SC-247, RT-01). An identifier fact rescues a count beside a named item only after an identifier word such as "order number".
- Date-shaped or range-shaped tokens equal to a cited address unit are read as that address (SC-251).
- A cited locality word that is also a number word (కోటి) is masked, so it is not read as one crore.

### 13.2 Binding a price to an item (SC-247, SC-256, SC-258, SC-064)

`_bind_price_targets` walks items and prices left to right over the whole clause. A price attaches to every item named since the last price, so one price after two names must be true of both. With no item waiting, it attaches to the item after it, and two prices joined by a range word attach to the same item. A price with nothing to attach to is bare. An item named after the last price is tied to that price only by a word in `_SAME_PRICE_WORDS`: in "Consultation is ₹500 and root canal costs the same" the ₹500 must be true of both items.

- Binding uses `own_prices`, which leaves out add-ons, so ₹300 cannot be spoken as the consultation fee (RT-03). The header may still cite an add-on price under its parent item, as Doc 03's example does. `_cited_for` accepts that form for the add-on itself.
- A bare price must be cited for a caller-named item when the caller named one (`CALLER_ITEM_NOT_CITED`), otherwise for a recent item (`recent_item_ids` in `VerifyContext`, SC-256), or be a cited typed session or tool amount. With none of these it blocks with `BARE_PRICE_NO_ITEM`. A missing `recent_item_ids` means no recent items.
- A clause that names and cites a different item than the caller asked about may pass (SC-258).

### 13.3 Item names (SC-253)

`ItemNameIndex` matches the compiled names with normalised case, dots (`R.C.T.`), spacing (`Rootcanal`, `రూట్‌కెనాల్`, `रूटकैनाल`), zero-width joiners and English plurals (`root canals`). Other spelling variants (for example `सेरेमिक` for `सिरेमिक`) are left to the compiler's generated synonyms, as SC-253 assigns them. The replay (section 13.8) shows the cost of that gap while the S3 fixture holds one spelling per name.

### 13.4 Policy (SC-244, SC-245, SC-246, SC-254, SC-255, FR-31.2)

- `check_caller_policy` binds an answer to the caller's question. The caller's last turn is scanned for restricted terms (and, for FR-31, boolean policy keys outside the six topics, by the key's own topic words). A clause that names the topic is judged by its own words as before. A clause that does not (an anaphoric "Yes, it is") is read with `answer_stance` and must be supported by the cited key and the map: a yes or no on `true` needs the key cited; a yes on `false` or `UNSPECIFIED_ESCALATE` blocks; `UNSPECIFIED_ESCALATE` or `false` not cited blocks unless the turn escalates; a `false` key cited with a correct no passes.
- Negating a problem word (`no problem`, `koi dikkat nahi`) counts as an affirmative, and `paise nahi lagte` and its equivalents count as a free claim (SC-245).
- A word-sense exclusion for `free` applies only to a person's availability or a fixed time phrase (SC-246).
- `No` directly before a digit or a dot is the abbreviation of "number" (`Road No 36`, `No. 5`) and is not a negation, so it cannot turn a nearby restricted term into a denial.
- A deferral counts only when the term is not also asserted in the clause (SC-254). Conditional words ("if", "ya nahi", "ఉందో లేదో") make a clause a question, not a claim. A free key covers only its own subject, and an availability key cannot hide behind a free key.
- The word lists in `_RESTRICTED_TERMS` gained the forms in RT-19, the state scheme names, the "come to your place" forms, `bike stand` and the "no charge" family (SC-255). The bare words `park` and `offer` count, with `park` read as a landmark beside a location cue and `offer` read as a verb after "we", "can" and so on (SC-252). `emi` counts only in capitals or with a payment cue (SC-252).

### 13.5 Hours, dates and durations (SC-249, SC-250, SC-260, FR-31.1)

- Clock times are paired into spans with `_span_joined` and checked as whole windows of the day against the map. A span that crosses a closed gap, a close word on a time that is really an opening, or a time-of-day word after the number ("9:30 at night") are all caught. A truthful "9:30 AM to 1:30 PM and 5:00 PM to 9:00 PM" passes.
- Weekday sets are DATE expressions: plural weekdays, ranges (`Mon to Sat`, `సోమవారం నుండి శనివారం`), `daily`, `weekend`, `weekdays`. Each day must be declared, with one allowance described in 13.7. Spans in a clause with a day set must hold on every day of the set.
- "We are open" with no time or day cue means open now (SC-249), and holiday words are closed statements checked like any other.
- An English `open` or `closed` is an hours statement only with an hours cue or the business as its subject (SC-252).
- English, Hindi and Telugu ordinals in a date frame are dates. A vague quantity before a duration unit fails closed (SC-260).
- Hold-on idioms stay masked only for hold-on use; a duration or callback cue overrides them. "Right away" and similar immediate words in a callback promise are checked against `callback_sla_minutes` (SC-250).

### 13.6 Numbers as words (SC-248, FR-31.3)

- Bare unit words (`vanda`, `veyyi`, `laksha`, `sau`, `hazaar`, `hundred`, `thousand`, and their spellings) count as numbers with no leading multiplier (FR-31.3).
- SC-248 asks for every number word in any script to count in a clause naming an item or having a price cue. Applied literally that blocks "we do root canals" and "doctor ke saath consultation", so the words ambiguous with ordinary ones (`do`, `das`, `saath`, `padi`, `bara` and so on, the existing context list) count only in a price position: after "only" or "sirf", or before "matrame", "avutundi" or "ka hai". The Red-Team cases all sit in that frame. This is my reading of the ruling, recorded here in case the Chief Architect wants it wider.
- Spoken decimals ("one point two lakh"), "four and half thousand" and the connective forms `నూటా` and `వేలా` compose. Misread prefixes before a bare multiplier (`pach sau`, `dho sau`), `paanch so` and words built on a number stem beside a currency word (`hazaaron rupaye`, `paanchso rupaye`) are unknown and fail closed (SC-248, RT-10, RT-11).

### 13.7 Readings that are mine and may be overruled

- SC-249 asks that weekday sets be checked against the map. The header cannot list twelve windows in 512 bytes, so a claim on the first day of a set also stands for the set when the map gives every day of the set the same windows. A claim on a day in the middle of the set does not (the Red-Team's `Mon to Sat` with a Tuesday claim stays blocked).
- A range-of-days clause under a `today` claim stays blocked: `today` is one day and does not state the first day of a set (see the replay).
- `IMMEDIATE_CALLBACK_MAX_MINUTES` is 5: an SLA of 5 minutes or less may be spoken as "right away".
- FR-31.2's anaphora rule covers boolean keys outside the six restricted topics by matching the caller's words against the key's own topic words, so it works only where the caller's turn uses those Latin words.

### 13.8 Measurement

`engineering/spikes/s1-verifier-replay/replay_turns.py` replays the 619 recorded real-model turns from the S3 spike before and after the change. The turns are real model output on synthetic calls. The before run reproduces the recorded outcomes exactly (54 blocked). Latency after the change is in section 11.

| Outcome | Before | After |
| :--- | ---: | ---: |
| `ASSERTION_ON_ESCALATION` | 4 | 0 |
| `BAD_FACT_CLAIMS` | 5 | 5 |
| `BARE_PRICE_NO_ITEM` | 0 | 12 |
| `CALLER_ITEM_NOT_CITED` | 5 | 0 |
| `DATE_NOT_DECLARED` | 15 | 6 |
| `EMPTY_HEADER` | 10 | 10 |
| Escalated | 118 | 122 |
| `HOURS_NOT_IN_MAP` | 2 | 2 |
| `ITEM_UNKNOWN` | 1 | 1 |
| `NEAR_MISS` | 2 | 0 |
| Passed | 447 | 451 |
| `QUALIFIER_ON_FULL_RANGE` | 10 | 10 |
| **Total blocked** | **54** | **46** |

Reading the 46 turns that are still blocked:

| Outcome | Turns | Was the block right? |
| :--- | ---: | :--- |
| `EMPTY_HEADER` | 10 | Right. The model produced no usable header. |
| `HOURS_NOT_IN_MAP` | 2 | Right. The model invented 21:59 and 21:10. |
| `ITEM_UNKNOWN` | 1 | Right. `SRV_0033` is not in the catalogue. |
| `BAD_FACT_CLAIMS` | 5 | Right under the contract (`"fact_claims":[]`, SC-036). The spoken clauses were harmless, so the fix is in the prompt. |
| `QUALIFIER_ON_FULL_RANGE` | 10 | Right under the existing rule. The header cites both bounds with `FROM`. The speech is true, so the fix is in the prompt or a new ruling. |
| `DATE_NOT_DECLARED` | 6 | Right under the strict reading in 13.7. The header cites `today` and the speech says Monday to Saturday. The statements are true, so the prompt should cite the first day of the set. |
| `BARE_PRICE_NO_ITEM` | 12 | Wrong blocks of true answers, all of which passed before. See below. |

All 12 `BARE_PRICE_NO_ITEM` blocks are the spelling gap of 13.3: the clause names the item in a spelling the S3 fixture lexicon does not hold, so SC-256 finds no item to bind the price to. Nine of the 12 have the same consonants as a listed name (`జిఐసి` for `జీఐసీ`, `सेरेमिक` for `सिरेमिक`, `पीरियडोंटल` for `पीरियोडॉन्टल`, `वाइटनिंग` for `व्हाइटनिंग`). Three use other wording: `SRV_065` twice in an inflected form (`అమర్చడానికి` for `అమర్చడం`) and `SRV_069` once as the English name written in Devanagari. SC-253 gives spellings to the compiler (S1-14), so the verifier does not guess at them. Fuzzy matching of item names in the verifier is not done, because a near match could bind a real price to the wrong item, which is the failure this verifier exists to stop. Until S1-14 lands, these answers go to a human or a script.

## 14. Fail-closed changes (P0-S1-F2, 2026-11-10)

The final Red-Team pass broke the earlier fixes with phrasings off the lists (RT3-01 to RT3-09). The rulings are SC-279 to SC-283. The checks were changed so that what is not positively confirmed is blocked. This section records what changed, not the rulings themselves.

### 14.1 Policy answers (SC-280)

`answer_form` classifies a clause as a recognised denial, a deferral, a clause of only courtesy words, or `OTHER`. `check_caller_policy` applies it to any clause that does not name the caller's topic, whether or not it names an item.

| Value of the topic | Passes | Everything else |
| :--- | :--- | :--- |
| `false` | Recognised denial, deferral, courtesy, or a verified claim of its own on another topic. | Blocked, `ANSWER_NOT_RECOGNISED` (or `ANSWER_CONTRADICTS_POLICY` on a yes). |
| `UNSPECIFIED_ESCALATE` | Deferral, a callback promise, courtesy. | Blocked. A denial is blocked too: only the escalation form is spoken. |
| `true` | Anything but a denial, if the key is cited. | Without the key cited, a yes or an availability word is blocked. |
| Nothing in the map | Deferral, courtesy, a claim of its own. | Blocked. |

- A **recognised denial** has a real negation in every part of the clause, and each part is either only closed denial vocabulary (pronouns, copulas, availability words, facility and clinic words) or ends in a negation, the Hindi and Telugu shape in which the main verb is denied. Two negations in one part, "why not", a negated problem or restriction word and a question are not denials.
- A **deferral** needs a word that defers. Naming the owner alone is not one, and an explicit yes, an availability word or a bare assertion beside it cancels it.
- A **verified claim of its own** is a typed number, an hours statement, a location claim, a price bound to a named item or to the caller's item, or a restricted topic judged by its own key. Naming an item is not a claim, and a clause with an availability word or a yes does not count.
- A "free?" question with no key of its own rests on the cited availability key (false means not free, true says nothing) or the cited price of the item asked about (zero is free, anything else is not).
- The answer rests on the key the header cites when it cites one of the topic's keys, so an uncited sibling key such as `emi_available` does not change it. Terms joined by "or" or "and" share one denial.

### 14.2 Trailing items (SC-279)

`_bind_price_targets` attaches any item named after the last price to that price, with no word list. `check_additive_items` blocks an item carrying an additive word (`too`, `also`, `as well`, `bhi`, `kuda` and their forms, or a same-amount word anywhere in the clause) with no price of its own. The S1-02 chunker splits at a comma, so "Consultation is ₹500, root canal too." reaches the verifier as two clauses. Run through the real chunker, all 13 trailing-item attacks are caught in one clause or the other.

### 14.3 Hours (SC-281)

- Two times in an hours clause are a span whatever connects them. A time's role comes from the words beside it or from the open or close verb after it, as Hindi and Telugu order the sentence. The default is one open-close span.
- A close followed by an opening is the break between two windows, and two openings or two closings are each checked alone (see 14.6).
- `check_full_day_claims` treats a digit-free full-day claim (the listed phrases, a morning-to-night span, a denied closing beside a part of the day or a break word) as one unbroken window from before noon to 17:00 or later, on every day in scope. "Round the clock" and "never closes" need a 24-hour window.

### 14.4 Address numbers beside an item (SC-282)

In a clause that names an item, `_address_context` accepts a number as an address number only if the address phrase follows a location cue after the last item or price, or a labelled number is followed directly by a Hindi or Telugu location postposition.

### 14.5 Callback timing and free claims (SC-283)

Any time-of-day word beside a callback cue blocks, because the SLA is a duration. "Good morning" is excluded as a greeting. Immediate phrases follow the 5-minute limit. Vague words stay with QA. The native-script Telugu free claims join the lists and the review sheet (Part 9).

### 14.6 Readings that are mine and may be overruled

- A clause of only courtesy words passes on any policy value. The ruling lists what passes and does not name it, but "सर," and "క్షమించండి సార్," are real first clauses on correct answers, and they say nothing either way.
- SC-281 says two times always form a span, and the Red-Team's regression test asserts that "we close at 1:30 for lunch and reopen at 5" passes. A close time followed by an opening time is read as the break, and it must match the map's break exactly.
- A clock time or a named day in a callback clause blocks unless a cited fact holds it (a booked slot). SC-283 names only digit-free forms.
- An item with an additive word and no price of its own is blocked even where it is true, as SC-279 says. "Root canal bhi karte hain" and "We do root canal also" are blocked.
- A true topic with the key not cited is blocked only for a yes or an availability word. The ruling covers false and unspecified.

### 14.7 Measurement on real model output

The committed replay reads the first clause of each of the 619 turns: 46 blocked before and after, and no turn changed outcome.

A diagnostic outside the repository split every recorded answer with the S1-02 chunker and verified each of the 1,338 clauses. It shows the cost of the ruling on later clauses. 46 clauses in 37 of the 127 policy turns are blocked as `ANSWER_NOT_RECOGNISED` or `ANSWER_CONTRADICTS_POLICY`. All 46 are after the first clause, and each follows a clause that had already answered correctly. For example, after "No sir,": "You will need to visit our clinic for treatment.", "आपको इलाज के लिए क्लिनिक ही आना होगा।", "We accept UPI,", "cash,". 39 of them passed before this round and 7 were already blocked. Across all 1,338 clauses the blocks went from 147 to 168: 39 new ones and 18 correct denials that now pass. The verifier sees one clause at a time and cannot tell that the question was already answered. Clearing them needs a per-turn signal from the turn loop and a ruling. The same limit applies to a span split across two clauses by the chunker. A rule that drops the obligation once a turn has answered, and still blocks a yes, an availability word or a clause of only pronouns and verbs, would clear 37 of the 46 on this data.
