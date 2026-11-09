# Design: Zero-Guess Verifier and number normalizer (P0-S1)

Owner: Role 02. Status: implemented in Phase 0 against draft contracts. Governing text: Doc 03 §4, `engineering/spec-corrections.md` (FR-03, FR-12, SC-003, SC-029 to SC-038, SC-056, SC-060 to SC-068, SC-143, SC-220 to SC-225).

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
- `BLOCKED_ORPHAN_NUMBER`: any clock time, duration, date, phone, count or unparseable number-like token not declared in the header or a cited typed fact, and any percentage not declared in `discount_claims` (Doc 03:135, SC-030, SC-032, SC-003, SC-222).
- `BLOCKED_POLICY`: a header policy claim not equal to the map; a restricted word without a declared claim (unless status is `ESCALATE`, SC-037); `UNSPECIFIED_ESCALATE` not escalated; "free" without a true key containing the word `free` or a price of zero on the cited item (SC-038, SC-221); a discount claim outside `ALLOW_UP_TO_X_PCT`, over `max_discount_pct`, or on a non-negotiable item (SC-220, SC-222).
- `BLOCKED_HOURS`: an hours claim the map or the current IST time contradicts, an open-or-closed statement without an hours claim (SC-029), a "right now" statement without a `today` claim (SC-224).

A restricted term can carry its own "no". `offer ledu` and `offer nahi` are read as denials, exactly as `discount ledu` is, so a correct denial passes when `max_discount_pct` is declared false and blocks when a discount exists. The exceptions are terms where the "no" is the claim: every "free" term (`charge ledu`, `no charge`) and `no cost emi`. Reading those as denials would let an unbacked promise through, because a denial passes when the business says it is not free. `test_term_negation.py` lists all 24 such terms, so a new one has to be classified.

## 6. Number handling

Numbers are found in every language regardless of the call language, because callers and the LLM code-switch. Composition covers Indian forms: lakh and crore, "twenty-four hundred", "pandrah sau", `dedh`, `dhai`, `saadhe`, `sava`, `paune`, Telugu `-న్నర`, sandhi hundreds such as రెండొందలు and fused forms such as నాలుగువందల. A run of adjacent numbers that do not compose is a digit read-out if long enough, otherwise a block ("do-teen sau", "ten fifteen minutes"). Near-misses are caught with a deletion-index edit-distance check that runs in microseconds. Approximation cues ("around", "lagbhag", "దాదాపు") beside a number block. A short per-language idiom list ("ek minute", "okka nimisham", "one moment") is the only exception (SC-032).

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

## 8. Test plan

Pytest under `apps/voice-orchestrator/tests/`. Hand-checked number table (at least 300 cases, 5 language modes) and a Hypothesis property test rendering integers from 0 to 99,99,999 in `en-IN`, `hi-IN` and `te-IN` words. Parametrized pass and block cases for ranges, durations, dates, addresses, callback times and hours (at least 10 each). Restricted words in every language and script. Malformed-header cases, cross-item lying, 50-plus harmless clauses including Doc 06 scripts, and a performance test of at least 100,000 `verify` runs reporting real P50 and P95. `test_contract_rulings.py` covers SC-220 to SC-224. `test_number_sources.py` asserts that every form transcribed from a public reference parses to the value that reference gives, that ordinary words do not become near-misses of the larger tables, and that no number word means two different numbers.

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

**Verdict against the target.** P50 is under 500 µs in every run. P95 meets the target while the processor runs at full speed: 156.6 µs over 100,000 runs on the final code, with P99 at 247.6 µs. When this computer was slowed under sustained load, P95 was 719 to 889 µs, which misses the target.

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
