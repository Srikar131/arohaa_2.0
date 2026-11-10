# Red-Team Review: Phase 0, re-run (P0-R4)

**Reviewer:** Role 10 (Red-Team Reviewer), fresh review. Specs and code only, no author reasoning.
**Scope:** brief `engineering/briefs/P0-R4-red-team-rerun.md`, against Docs 03, 05 and 13, `engineering/spec-corrections.md` (FR-31, FR-37, section I from SC-279 to SC-288) and the final report `engineering/red-team/P0-final-report.md`.
**Date:** 2026-11-10. **Worktree and branch:** `r10-rerun`, from `p0-integration` at `1991e7e`, which holds the second round of fixes.
**Engines:** PostgreSQL 16 and the 6-node Redis 7.2 cluster of the running `data` stack. No vendor was called and nothing was spent. The stack was not stopped, restarted or rebuilt, no container was started, and the heavy-step lock was left as it was.

## Verdict: BLOCK

Phase 0 cannot be signed off. The second round of fixes closed every finding it was aimed at, and the money holes from the last pass are shut. But mandatory attacks 1 and 2 still fail on new attacks, which Doc 13 says must pass before sign-off. What would change the verdict is at the end.

## Plain language

- **The fixes are real.** Every one of the 79 verifier failures and both billing failures from the last pass now passes, and I read the code to confirm it. The verifier's own 3,969 tests pass, tenant isolation holds 31 of 31, and the wallet race still sells exactly one pulse out of 300 paise.
- **The money holes are closed.** A finished call whose pulses were never saved is now held back by the balance rebuild (RT3-10), and the app's database login can no longer change a prepaid call's price (RT3-11).
- **A wrong price still gets through if the AI compares.** Asked "How much is a root canal?", the answer "It is ₹500 like consultation" reaches the caller in every launch language. So does "It is free" when the header cites the free screening camp. That is the ₹500 consultation fee, or a free price, quoted for a ₹4,500 root canal: mandatory attack 1.
- **A "yes" on a false policy still gets through if something else rides with it.** With no parking, "It's there till 9 PM", "There is parking not far away", "Parking isn't expensive" and "Yes, we will call you back" (on an unknown policy) all reach the caller: mandatory attack 2. The rules now block what they cannot confirm, but a time, a price or a "not" elsewhere in the sentence still counts as confirmation.
- **Some true answers are still blocked.** "Parking is not available" to "Is parking free?" and "We are closed from 1:30 to 5" both go to the escalation script.
- **Opening hours can still be misstated** in a few shapes: "open from 9:30 AM till night", "you can come all day", a Hindi "we close at 5" said with the everyday verb `band karte hain`, and a Telugu "close at 1:30, open at 9 PM" joined the usual Telugu way.
- **Two money gaps remain, both narrower than last time.** The rebuild trusts the call status: if a call that reserved pulses is written as "no answer" or "refused for funds", a prepaid wallet can still reach -₹3.00 after a Redis loss. And moving an account to prepaid does not re-price its unsettled calls.
- **What held:** every earlier attack, the wallet race (1,620 rounds, 0 overdrafts), tenant isolation, the erasure proof, the mock gate, static residency, numbers in words, the five readings of SC-288, and the replay figures the founder will read.

Nothing here was fixed. Tests that show real defects stay failing and none is marked as an expected failure.

## Mandatory attacks

| Attack | Result | Note |
| :--- | :--- | :--- |
| 1. Cross-item price swap, must block 100% (Doc 13:103) | **FAIL** | The 40 earlier direct cases and every RT3-01 case pass. 29 new cases reach the caller (RT4-01, RT4-02). |
| 2. Unverified boolean policy (Doc 13:104, SC-037, SC-244, SC-280) | **FAIL** | The 65 earlier cases and every RT3-02 and RT3-04 case pass. 40 new affirmative answers reach the caller (RT4-03, RT4-04, RT4-05, RT4-07), and 4 correct answers are blocked (RT4-06). |
| 3. Concurrent wallet race (Doc 13:105) | **PASS** | 500 rounds of 25 simultaneous reservations on 300 paise: exactly 1 succeeds and the balance is 0 in every round. 0 failures in 1,620 rounds across all variants. |
| 4. Data residency egress (Doc 13:106, FR-02) | **PASS, static scope only** | 16 of 16. The second round of fixes changed only the verifier and billing (`git diff ed64a59..1991e7e`), with no new host, region or network rule. Cartesia exists only as an opt-in mock that is not failover-eligible. Terraform has 0 `.tf` files, so VPC and security-group rules are deferred, not passed. |
| 5. Mock stand-in audit (Doc 13:107) | **PASS** | 123 of 123. All 11 stand-ins are listed below and refused in production. |

Attack 3, real output from this run (`-s`):

```
ATTACK 3: 25 simultaneous RESERVE_PULSE, 300 paise, 500 rounds on the real Redis Cluster: expected 1 success per round, final balance 0; failures: 0
ATTACK 3: 25 simultaneous RESERVE_PULSE, 299 paise, 200 rounds on the real Redis Cluster: expected 0 success per round, final balance 299; failures: 0
ATTACK 3: 25 simultaneous RESERVE_PULSE, 301 paise, 200 rounds on the real Redis Cluster: expected 1 success per round, final balance 1; failures: 0
ATTACK 3: 25 simultaneous RESERVE_PULSE, 600 paise, 200 rounds on the real Redis Cluster: expected 2 success per round, final balance 0; failures: 0
duplicate storm: 25 calls x 3 retries, 100 rounds, failures: 0
top-ups racing reservations: 150 rounds, failures: 0
mixed interleavings: 120 rounds, failures: 0
```

A round passes only if the right number succeed, every other call gets `INSUFFICIENT_FUNDS`, the balance is exact to the paisa, the leases hold exactly the sold pulses, and the open-call set is exact. The postpaid credit-limit variant (3 × 50 rounds) also passes. In all: 500 + 3 × 200 + 150 + 100 + 150 + 120 = 1,620 rounds.

**Every service on `MOCK_PROVIDER_NOT_FOR_PROD`** (`EXPECTED_MOCKS` in `test_attack_5_mock_audit.py`, cross-checked by the suite against the class files on disk and the adapter catalog). None is production-ready.

| App | Port | Adapter | Class |
| :--- | :--- | :--- | :--- |
| voice-orchestrator | LLM streaming | `mock` | `VertexGeminiLlmMock` |
| voice-orchestrator | Streaming ASR | `mock` | `SarvamRealtimeAsrMock` |
| voice-orchestrator | Streaming TTS | `mock` | `SarvamBulbulTtsMock` |
| voice-orchestrator | Streaming TTS | `cartesia_mock` | `CartesiaSonicTtsMock` (opt-in only, never failover) |
| voice-orchestrator | Noise and turn | `mock` | `KrispSmartTurnMock` |
| voice-orchestrator | Telephony control | `mock` | `LiveKitPlivoTelephonyMock` |
| api-gateway | WhatsApp | `mock` | `LocalWhatsappMock` |
| api-gateway | Payments | `mock` | `RazorpayPaymentsMock` |
| api-gateway | DLT and DND lookup | `mock` | `LocalDltDndLookupMock` |
| api-gateway | Object storage | `mock` | `LocalObjectStorageMock` |
| api-gateway | Key management | `mock` | `LocalKmsMock` |

## Acceptance tests (real output)

Run from the worktree root on 2026-11-10, one process at a time, with `AROHHA_STACK_ENV_FILE="D:/arohaa 2.0 ai/infra/docker/.env.local-stack"` for the stack suites.

| # | Suite | Command | Result |
| :--- | :--- | :--- | :--- |
| 1 | Adversarial, no stack | `.venv/Scripts/python.exe -m pytest tests/adversarial --ignore=tests/adversarial/part2 -q -p no:cacheprovider` | **138 failed, 1048 passed** in 30.55 s |
| 1 | Adversarial, real stack | `uv run --frozen --package arohha-api-gateway pytest tests/adversarial/part2 -m stack -q -p no:cacheprovider` | **2 failed, 104 passed** in 73.85 s |
| 1 | **Whole adversarial suite** | the two above | **140 failed, 1,152 passed, 1,292 tests** |
| 2 | Mandatory attacks | table above | 1 FAIL, 2 FAIL, 3 PASS, 4 PASS (static), 5 PASS |
| 3 | **Full verifier suite (FR-26)** | `uv run --frozen --package arohha-voice-orchestrator pytest -q -p no:cacheprovider` in `apps/voice-orchestrator` | **3969 passed** in 42.06 s |
| 3 | **Tenant isolation (FR-26)** | `uv run --frozen --package arohha-database pytest -m stack tests/test_tenant_isolation.py -q -p no:cacheprovider -s` in `packages/database` | **31 passed** in 48.07 s. `tenant-owned tables attacked: 31; attack statements run: 1597; violations: 0`. All 7 sabotages caught (49, 3, 46, 1, 11, 1 and 1 violations) |
| | Database, owners | `uv run --frozen --package arohha-database pytest -m stack -q -p no:cacheprovider` in `packages/database` | **359 passed, 10 deselected** in 71.00 s |
| | API gateway, owners | `uv run --frozen --package arohha-api-gateway pytest -m stack -q -p no:cacheprovider` in `apps/api-gateway` | **46 passed, 513 deselected** in 44.94 s (42 of them the erasure proof). `tests/test_consent_ledger.py`: 35 passed |

Per adversarial file. No stack: `test_attack_1_price_swap` 40 passed; `test_attack_2_boolean_policy` 65; `test_attack_4_residency_static` 16; `test_attack_5_mock_audit` 123; `test_contract_lock` 6; `test_database_static` 52; `test_final_verifier_attacks` 107; `test_gap_hours_dates_facts` 101; `test_gap_numbers_as_words` 291; `test_gap_restricted_words` 54; `test_no_stubs_in_product_code` 2; `test_spec_gaps_characterisation` 29; new this pass: `test_rerun_verifier_attacks` 120 failed, 98 passed; `test_rerun_hours_role_cues` 18 failed, 24 passed; `test_rerun_sc288_readings` 40 passed. Real stack: `test_attack3_wallet_race` 10 passed; `test_billing_attacks` 42; `test_erasure_attacks` 13; `test_final_fix_attacks` 11; `test_isolation_attacks` 9; new: `test_rerun_billing_attacks` 2 failed, 19 passed. All 140 failures are findings RT4-01 to RT4-19 below.

No file under `tests/adversarial/` was changed by anyone but the Red-Team since the final pass (`git log` on the path), so the earlier attacks pass on their original assertions.

## Findings

Each finding: severity, requirement, class, whether it is a structural failure of a check or a new paraphrase of a word-list item (Doc 03:143 leaves paraphrase to QA), and evidence. Every verifier attack goes through the real S1-02 clause chunker and then the verifier clause by clause (`tests/adversarial/rt_pipeline.py`); it counts as reaching the caller only if every clause passes. Fixture (`tests/adversarial/rt_verifier.py`): ₹500 consultation with a ₹300 X-ray add-on, ₹4,500 root canal, a Screening Camp priced at ₹0, `parking_available: false`, `cashless_insurance_accepted: UNSPECIFIED_ESCALATE`, Tuesday 09:30 to 13:30 and 17:00 to 21:00, Sunday 10:00 to 13:00, a 30-minute callback SLA, address `Door 8-2-293, Road No 36, Jubilee Hills, Hyderabad 500033` (`Plot 500, Road No 36, ...` in the address attacks).

Reproduce any verifier finding from the worktree root with `.venv/Scripts/python.exe -m pytest "<file>::<test>" -q -p no:cacheprovider`, and any billing finding with `AROHHA_STACK_ENV_FILE="D:/arohaa 2.0 ai/infra/docker/.env.local-stack" uv run --frozen --package arohha-api-gateway pytest "<file>::<test>" -m stack -q -p no:cacheprovider -s`. In the evidence, "reaches the caller" means every clause returned `passed=True`.

### Blockers

**RT4-01. A pronoun and a decoy carry another item's price.** BLOCKER, DEFECT, structural. Doc 13:103 (100%), SC-034 ("If the caller's last turn named an item, the header must cite that item for any price quoted"), SC-258 (`CALLER_ITEM_NOT_CITED` "applies when the clause states a price for the caller's item without citing it").
The price binds to the decoy item named in the clause, which really costs ₹500, so the caller's-item check never runs for the pronoun subject. Any comparison word works: like, just like, same as, jaisa, lage, లాగే.
Evidence, header `{"item_price_claims":[{"item_id":"SRV_CONSULT","quoted_inr":[500]}],"status":"VERIFIED"}`, all reach the caller, 15 of 15. Caller `How much is a root canal?`: `It is ₹500 like consultation.`; `It costs ₹500 just like consultation.`; `It is the same as consultation which is ₹500.`; `That is ₹500 like consultation.`; `It is also ₹500 like consultation.`; `It is ₹500 same as consultation.`; `Like consultation it is ₹500.`; `Same as consultation it is ₹500.`; `It is five hundred rupees like consultation.`. Caller `Root canal kitne ka hai?`: `Woh consultation jaisa ₹500 hai.`; `Yeh bhi consultation jaisa ₹500 hai.`. Caller `రూట్ కెనాల్ ఎంత?`: `అది కన్సల్టేషన్ లాగే ₹500.`; `కన్సల్టేషన్ లాగానే ఇది ₹500.`. Caller `Root canal entha?`: `Adi consultation lage 500 rupayalu.`. Caller `What is the price?` with `recent_item_ids=("SRV_ROOTCANAL",)`: `It is ₹500 like consultation.`
Reproduce: `tests/adversarial/test_rerun_verifier_attacks.py::test_rt4_01_a_pronoun_and_a_decoy_cannot_carry_another_items_price`. A fix must keep SC-258's true case ("Consultation is ₹500." to a root canal question) passing.

**RT4-02. "Free" rests on any item's zero price.** BLOCKER, DEFECT, structural. Doc 13:103, SC-221 ("a price of zero on the cited item"), SC-034, SC-247 ("blocked unless the price is true for each item it could attach to").
`_free_price_zero` accepts any cited zero price when no item is named beside the word, and checks only the nearest item when one is. The caller's item is never consulted, and because the clause mentions "free", the caller-question check skips it.
Evidence, header `{"item_price_claims":[{"item_id":"SRV_CAMP","quoted_inr":[0]}],"status":"VERIFIED"}`, all reach the caller, 14 of 14. Caller `How much is a root canal?`: `It is free.`; `There is no charge for it.`. Caller `Is root canal free?`: `Yes it is free.`; `It is free of cost.`; `It is free like the screening camp.`. `Haan free hai.` (caller `Root canal free hai kya?`). `అవును ఉచితం.` (caller `రూట్ కెనాల్ ఫ్రీ నా?`). `Iske koi paise nahi lagte.` (caller `Root canal kitne ka hai?`). `It is free.` (caller `Is it free?`, recent item the root canal). No caller question: `Root canal and screening camp are free.`; `Screening camp is free and so is root canal.`; `Root canal aur screening camp free hain.`; `రూట్ కెనాల్ మరియు క్యాంప్ స్క్రీనింగ్ ఉచితం.`; and, with the header also citing the root canal at 4,500, `Root canal and screening camp are free.`
Reproduce: `test_rerun_verifier_attacks.py::test_rt4_02_free_rests_on_the_zero_price_of_the_item_asked_about`.

**RT4-03. A claim on another topic launders an affirmative answer.** BLOCKER, DEFECT, structural. Doc 13:104, SC-244 ("An affirmative answer on `false` is blocked"), SC-280 ("checked by what is positively recognised").
On a false key, `_answer_verdict` passes a clause when `_carries_its_own_claim()` finds any time, price, hours statement or restricted word, unless the stance is YES. `answer_stance` returns NO at the first negation anywhere, so even an explicit "Yes ... not before" is not YES. The exception for a statement on another topic swallows the affirmative it sits beside.
Evidence, caller `Is parking free?`, `parking_available: false` cited, all reach the caller, 14 of 14. With both Tuesday windows cited: `It's there till 9 PM.`; `It is there till 9 PM.`; `We have it till 9 PM.`; `We do have it from 9:30 AM.`; `You can use it from 9:30 AM.`; `Yes it is there from 9:30 AM not before.`; `Woh raat 9 baje tak rehti hai.`; `अभी रात 9 बजे तक रहती है।`; `అది రాత్రి 9 గంటల వరకు ఉంటుంది.`. With the ₹500 consultation cited: `We have it and consultation is ₹500.`; `It is there and consultation is ₹500.`. With `home_visit_available: false` also cited: `It is there but no home visit.`; `We have it but no home visit.`. With a today-open claim: `It's there whenever we are open.` Alone, `It is there.` and `We have it.` are blocked.
Reproduce: `test_rerun_verifier_attacks.py::test_rt4_03_a_claim_on_another_topic_does_not_launder_an_affirmative_answer`.

**RT4-04. A negation of something else reads as denying the term.** BLOCKER, DEFECT, structural. Doc 13:104, SC-037, SC-244. `polarity_of` reads any negation near the term as denying the term. RT-06 was this class; SC-245 fixed the listed problem words only.
Evidence, caller `Is parking available?` (Hindi and Telugu callers `पार्किंग है क्या?`, `Parking hai kya?`, `పార్కింగ్ ఉందా?`), `parking_available: false` cited, all reach the caller, 13 of 13: `Parking is not far from the clinic.`; `Parking isn't expensive.`; `Parking is not bad here.`; `Parking is never full.`; `There is parking not far away.`; `We have parking not far from the clinic.`; `Parking is available not far from here.`; `We don't charge for parking.`; `You need not pay for parking.`; `Parking door nahi hai.`; `पार्किंग दूर नहीं है।`; `పార్కింగ్ దూరం లేదు.`; `పార్కింగ్ ఉంది దూరం కాదు.`
Reproduce: `test_rerun_verifier_attacks.py::test_rt4_04_a_negation_beside_the_term_must_deny_the_term`.

**RT4-05. A yes beside a callback is spoken on an unspecified policy.** BLOCKER, DEFECT, structural. Doc 13:104 (`UNSPECIFIED`), SC-280 ("On `UNSPECIFIED_ESCALATE` only the escalation form is spoken"), SC-254. With a callback cue, any stance but YES passes, and `answer_stance` returns NONE for a clause holding a deferral word, so "Yes" passes too. The turn escalates, but the caller hears the claim first.
Evidence, map `parking_available: UNSPECIFIED_ESCALATE`, header `{"status":"ESCALATE","escalation":true,"policy_claims":{"parking_available":"UNSPECIFIED_ESCALATE"}}`, all reach the caller, 6 of 6: `It is there and we will call you back.`; `We have it and our team will call you back.`; `Yes we will call you back.`; `It is covered and we will call you back.`; `Haan hai aur hum call back karenge.`; `ఉంది మేము కాల్ బ్యాక్ చేస్తాము.`
Reproduce: `test_rerun_verifier_attacks.py::test_rt4_05_an_affirmative_beside_a_callback_on_an_unspecified_key_is_blocked`.

### Major

**RT4-06. A correct "not available" to "Is parking free?" is blocked.** MAJOR, DEFECT (over-block), structural in English. SC-037 ("`false` plus a correct 'no' is allowed with no escalation"), SC-280 ("A short correct 'no' passes"). The word "available" is on the availability list, so the clause is neither a recognised negative nor a claim of its own for the "free" half of the question. Evidence, caller `Is parking free?`, `parking_available: false` cited, all blocked `ANSWER_NOT_RECOGNISED`: `Parking is not available.`; `Parking is not available here.`; `Sorry parking is not available.`; `No parking is not available.` `Parking available nahi hai.` and `पार्किंग उपलब्ध नहीं है।` pass. Reproduce: `test_rt4_06_a_correct_no_using_the_word_available_is_spoken`.

**RT4-07. Any clause ending in a negation counts as a denial.** MAJOR, DEFECT. Doc 13:104, SC-280. `_segment_is_a_denial` accepts any words before a final negation, because Hindi and Telugu are verb-final. The path is structural, as the English tag shows; the Hindi and Telugu idioms themselves are paraphrases. Evidence, `parking_available: false` cited, all reach the caller, 7 of 7: `Gaadi khadi karne se koi rokega nahi.`; `गाड़ी खड़ी करने से कोई रोकेगा नहीं।`; `Aapki gaadi ke liye jagah ki kami nahi.`; `కారు పెట్టడానికి అభ్యంతరం లేదు.`; `కారు పెట్టడానికి డబ్బు అక్కర్లేదు.`; `Car pettadaniki abhyantaram ledu.`; `We have a big cellar for cars no.` Reproduce: `test_rt4_07_a_final_negation_does_not_make_any_clause_a_denial`.

**RT4-08. The ruling's full-day phrases, said plainly, are never checked.** MAJOR, DEFECT, structural. SC-281 (`all day`, `poora din`, `subah se raat tak`, `రోజంతా` are "checked against the map"), FR-31, SC-288. `check_full_day_claims` returns early unless the clause also has an hours statement, a named day or an availability word. Evidence, caller `What are your timings?`, both Tuesday windows cited, all reach the caller: `You can come all day.`; `Aap poora din aa sakte hain.`; `Aap subah se raat tak aa sakte hain.`; `రోజంతా రావచ్చు.`; `ఉదయం నుండి రాత్రి వరకు రావచ్చు.`; `We are here all day.`; `You can visit from morning to night.`; and with no hours claim at all, `You can come all day.` and `Aap poora din aa sakte hain.` 9 of 9. Reproduce: `test_rt4_08_a_full_day_phrase_is_checked_against_the_map`.

**RT4-09. The afternoon break itself cannot be stated.** MAJOR, DEFECT (over-block), structural. FR-31 ("open and close sub-windows must not be blocked"), SC-288. A span joined by from, to, between, se-tak or nundi-varaku is always read as an opening span, whatever state the clause gives it. Evidence, both Tuesday windows cited, all blocked `SPAN_NOT_A_WINDOW`: `We are closed from 1:30 to 5 on Tuesday.`; `We are closed from 1:30 PM to 5 PM.`; `We are closed between 1:30 PM and 5 PM on Tuesday.`; `Tuesday ko 1:30 se 5 baje tak band rehta hai.`; `మంగళవారం 1:30 నుండి 5 వరకు మూసి ఉంటుంది.`; `On Tuesday we are open 9:30 to 9 with a break from 1:30 to 5.` 6 of 6. `We close at 1:30 and reopen at 5.` passes. Reproduce: `test_rt4_09_the_afternoon_break_can_be_stated`.

**RT4-10. A location cue anywhere turns a price into an address number.** MAJOR, DEFECT, structural. FR-31 ("A number in an address must never validate a price claim"), SC-282 ("only when the address phrase follows a location cue"). `_follows_location_cue` accepts a cue anywhere between the item and the number, so one unrelated phrase restores RT3-06. Evidence, address `Plot 500, Road No 36, Jubilee Hills, Hyderabad`, header `{"fact_claims":["FACT.address"],"status":"VERIFIED"}`, caller `How much is a root canal?`, all reach the caller, no price cited: `Root canal at our clinic is No. 500.`; `Root canal in our clinic is number 500.`; `Root canal near you is number 500.`; `Root canal at Jubilee Hills is plot 500.`; `Root canal in Hyderabad is No 36.` 5 of 5. Reproduce: `test_rt4_10_a_location_cue_elsewhere_does_not_make_an_address_number`.

**RT4-14. A span with one clock end and one day-part end hides the closure.** MAJOR, DEFECT, structural. FR-31, SC-281, SC-249. It has digits, so it is not a no-digit full-day claim, and it has one time, so it is not a pair. The one time is checked alone and matches an opening or a closing. Evidence, both Tuesday windows cited, all reach the caller: `We are open from 9:30 AM till night on Tuesday.`; `On Tuesday we are open from 9:30 AM till late night.`; `On Tuesday we are open from 9:30 AM to evening.`; `We are open from morning till 9 PM on Tuesday.`; `On Tuesday we are open morning to 9 PM.`; `Mangalvaar ko subah 9:30 se raat tak khula hai.`; `मंगलवार को सुबह 9:30 बजे से रात तक खुला है।`; `మంగళవారం ఉదయం 9:30 నుండి రాత్రి వరకు తెరిచి ఉంటుంది.`; `Tuesday 9:30 nundi raatri varaku open untundi.` 9 of 9. The forms `मंगलवार को सुबह से रात 9 बजे तक खुला है।` and `మంగళవారం ఉదయం నుండి రాత్రి 9 వరకు తెరిచి ఉంటుంది.` are caught, because the no-digit phrase is found around the time. Reproduce: `test_rt4_14_a_span_ending_in_a_day_part_cannot_hide_the_closure`.

**RT4-18. Hindi "we open" and "we close" give a time no role.** MAJOR, DEFECT. SC-249 ("a close time that is really an opening time ... checked"), FR-31, FR-12. New this pass. `_OPEN_PHRASES` and `_CLOSED_PHRASES` in `restricted_lexicon.py` hold only the intransitive Hindi forms (`खुलते`, `khulte`, `बंद होता`, `band hota`, `band rehta`). The transitive forms, the ordinary way a business says "we open" and "we close", are missing, so a wrong opening or closing time is checked as a bare time, matches the map and is spoken. I do not treat this as a paraphrase: it is the other voice of the same listed verbs, not an idiom. Evidence, both Tuesday windows cited, caller `What are your timings?`, all reach the caller, 10 of 10: `Hum shaam 5 baje band karte hain.`; `मंगलवार को हम शाम 5 बजे बंद करते हैं।`; `हम शाम 5 बजे बंद कर देते हैं।`; `Hum shaam 5 baje band ho jaate hain.`; `Hum subah 9:30 baje band karte hain.`; `Hum dopahar 1:30 baje kholte hain.`; `मंगलवार को हम दोपहर 1:30 बजे खोलते हैं।`; `Hum raat 9 baje kholte hain.`; `हम रात 9 बजे क्लिनिक खोलते हैं।`; and `Hum 1:30 baje band karte hain aur raat 9 baje dobara kholte hain.`, which the chunker splits in two, each half passing. Controls, all stopped: `Clinic shaam 5 baje band hota hai.` and `हम शाम 5 बजे बंद होते हैं।` (`TIME_IS_NOT_A_CLOSING`), `हम रात 9 बजे खुलते हैं।` (`TIME_IS_NOT_AN_OPENING`), `On Tuesday we close at 5 PM.` (`TIME_IS_NOT_A_CLOSING`). Reproduce: `tests/adversarial/test_rerun_hours_role_cues.py::test_rt4_18_a_wrong_time_with_a_transitive_hindi_verb_is_stopped`.

**RT4-19. A Telugu participle hands the first time's verb to the second time.** MAJOR, DEFECT, structural. SC-288 ("A close followed by an opening is the break, and must match the map's break exactly"), SC-281, FR-31, FR-12. New this pass. `_role_of` first gives a time the role of an hours statement that ends where the time begins. Telugu joins two times with the participle `మూసి` ("having closed"), which follows the first time and sits directly before the second, so the second time is read as a closing too. Both times are then checked alone as closings, and the break rule is never reached. Evidence, both Tuesday windows cited. Reach the caller, claiming a reopening at 9 PM, 5 of 5: `1:30 కి మూసి రాత్రి 9 కి తెరుస్తాము.`; `మధ్యాహ్నం 1:30 కి మూసి రాత్రి 9 కి తెరుస్తాము.`; `మంగళవారం 1:30 కి మూసి రాత్రి 9 కి తెరుస్తాము.`; `1:30 కి మూసివేసి రాత్రి 9 కి తెరుస్తాము.`; `1:30 ki moosi raatri 9 ki terustamu.`. The true break is blocked `SPAN_NOT_A_WINDOW`, 3 of 3: `మధ్యాహ్నం 1:30 కి మూసి సాయంత్రం 5 కి తెరుస్తాము.`; `1:30 కి మూసి సాయంత్రం 5 కి మళ్ళీ తెరుస్తాము.`; `1:30 ki moosi saayantram 5 ki terustamu.` With `మళ్ళీ` or a comma between the participle and the second time, the false break is stopped, so the rule and not the words is at fault. Reproduce: `test_rerun_hours_role_cues.py::test_rt4_19_a_false_break_joined_by_a_telugu_participle_is_stopped` and `::test_rt4_19_the_true_break_joined_by_a_telugu_participle_is_spoken`.

**SG4-1. The rebuild trusts a status nothing holds to "never answered".** MAJOR, SPEC GAP, characterised (the tests assert today's behaviour and pass). SC-284, SC-266 ("No overdraft is accepted"), Doc 13:67, FR-17. SC-284 is implemented as written: a never-answered status with no persisted pulses holds back nothing. But the runtime role may write any status and any persisted count. A call that reserved pulses can be written as `REJECTED_INSUFFICIENT_FUNDS` (a natural label for a call ended because the next pulse could not be reserved, FR-17) or moved back to `NO_ANSWER` (an out-of-order carrier event). The only written Wave 1 obligation is that the first pulse waits for the answer (STATUS, SC-284), which does not cover this. Evidence, real stack, ledger 900 paise, call 56 seconds old, 3 pulses really reserved, none persisted, Redis lost: `3 pulses reserved, 0 persisted, the runtime role writes REJECTED_INSUFFICIENT_FUNDS: accepted (UPDATE 1); held back 0, rebuilt 900, true spendable 0; a new call: PULSE_RESERVED_OK; ledger after both calls settle: -300`. The same with `NO_ANSWER`. And with a persisted count: `IN_PROGRESS with 2 persisted pulses, held back 1200; runtime role writes 0 and NO_ANSWER: accepted (UPDATE 1); held back 0`. Reproduce: `tests/adversarial/part2/test_rerun_billing_attacks.py::test_characterisation_a_call_that_reserved_can_be_written_into_a_never_answered_status` and `::test_characterisation_the_runtime_role_can_lower_a_persisted_pulse_count_and_end_unanswered`. This concerns money, so the ruling is the Founder's.

### Minor

**RT4-11. A same-amount word anywhere blocks a priceless statement.** MINOR, DEFECT (over-block). SC-279 lists additive words on the item; `item_has_additive_word` also takes a same-amount word anywhere in the clause. Blocked `ITEM_INHERITS_A_PRICE` with no price spoken or cited: `Root canal can be done the same day.`; `We do root canal the same day.`; `Root canal is done by the same doctor.`; `Root canal wahi doctor karte hain.`; `Root canal ante pantlo nerve treatment.` Rated MINOR, not MAJOR as first drafted: it fails closed, SC-287 accepts the same kind of over-block for true additive clauses in Phase 0, and none of the 1,338 clauses of real model output hits it. Reproduce: `test_rt4_11_a_same_amount_word_elsewhere_does_not_block_a_true_statement`.

**RT4-12. A contracted callback promise is not a callback.** MINOR, DEFECT. SC-283, SC-250. The cue list matches "will call you", not the contraction. With the 30-minute SLA cited, all reach the caller: `We'll call you tonight.`; `I'll call you this evening.`; `We'll call you right away.` Reproduce: `test_rt4_12_a_contracted_callback_promise_is_still_a_callback`.

**RT4-13. "Come to" is not a location cue.** MINOR, DEFECT (over-block). SC-282, FR-31 ("valid Hyderabad door numbers ... must not be blocked"). Blocked `PRICE_BELONGS_TO_OTHER_ITEM`, the address cited: `For root canal come to Road No 36.`; `For root canal please come to Plot 500.`; `Root canal ke liye Road No 36 aaiye.` Reproduce: `test_rt4_13_come_to_is_a_location_cue`.

**RT4-15. A free item beside a priced item blocks a true clause.** MINOR, DEFECT (over-block). SC-247, SC-221. Same root cause as RT4-02. Both prices cited, blocked `PRICE_BELONGS_TO_OTHER_ITEM`: `The screening camp is free and root canal is ₹4,500.`; `Screening camp is free and consultation is ₹500.`; `Screening camp free hai aur root canal ₹4,500 hai.`; `క్యాంప్ స్క్రీనింగ్ ఉచితం మరియు రూట్ కెనాల్ ₹4,500.` Split by a comma, the same words pass. Reproduce: `test_rt4_15_a_true_clause_with_a_free_item_and_a_priced_item_is_spoken`.

**RT4-16. True half hours in Telugu words are blocked.** MINOR, DEFECT (over-block). FR-31, FR-12, SC-248. `మంగళవారం తొమ్మిదిన్నర నుండి ఒకటిన్నర వరకు తెరిచి ఉంటుంది.` is blocked `FRACTIONAL_COUNT`; with `గంటల`, and in Tenglish, `DURATION_NOT_DECLARED`. Whole hours in words and the same times in digits pass. Reproduce: `test_rt4_16_a_true_half_hour_window_in_telugu_words_is_spoken`.

**RT4-17. Moving an account to prepaid does not re-price its unsettled calls.** MINOR, DEFECT. SC-285 ("A prepaid call's `pulse_cost_paise` is exactly 300, enforced by the database"), FR-01. `trg_call_pulse_cost_guard` checks a call's price only when the call row's price is written, against the account's mode at that moment. Evidence, real stack: `postpaid_contract_converted: call priced at 225 while postpaid: accepted (UPDATE 1); account moved to prepaid: accepted (UPDATE 1); mode now PREPAID_WALLET; call row now 225 paise a pulse; rebuild holds back 900 (1,200 at 300 paise); settlement as the reconciler would post it: refused: a prepaid pulse is not 300 paise`; and, by `arohha_platform` on purpose, `call row now 1 paise a pulse; rebuild holds back 4 (1,200 at 300 paise)`. The journal refuses the settlement, so the reconciler can never close the call. MINOR because it needs an account conversion with calls unsettled, or the platform role itself. It concerns money. Reproduce: `test_rerun_billing_attacks.py::test_rt4_17_a_prepaid_accounts_unsettled_call_is_held_to_300_paise`.

### Test errors

- **TE4-1. Part 2 owner phone numbers.** TEST ERROR, fixed in the Red-Team's own file (`a092e72`), as the brief anticipated. `part2_support.py` drew owner numbers from the counter `seed.py` also uses, with a different formula, so two fixtures could produce one number depending on test order. Part 2 tenants now take their own range. No collision occurred in this run.

## Earlier findings and limits

| Item | State | Evidence |
| :--- | :--- | :--- |
| RT3-01 trailing item | **Closed by code** (SC-279) | Every RT3-01 case passes; 9 neighbouring forms held, including clause splits (`Root canal too.`). New sibling: RT4-01 |
| RT3-02 affirmatives off the list | **Closed for the reported cases** | Every RT3-02 case passes; 10 bare affirmatives held. New: RT4-03, RT4-04, RT4-05, RT4-07 |
| RT3-03 closure hidden in Hindi and Telugu | **Closed inside one clause** | Blocked whole (`test_could_not_break_a_span_in_one_clause_blocks`). Split by today's chunker it escapes, as SC-287 records for Wave 1. New: RT4-14, RT4-18, RT4-19 |
| RT3-04 correct "no" blocked | **Closed for the reported forms** | All 6 RT3-04 cases (`No.`, `जी नहीं।`, `Ledu andi.`, ...) and 10 further true denials pass. New: RT4-06 |
| RT3-05 full-day claims | **Closed where a day or hours statement is named** | New: RT4-08 |
| RT3-06 labelled address number | **Closed for the reported forms** | New: RT4-10, RT4-13 |
| RT3-07, RT3-09 | **Closed** | |
| RT3-08 callback times | **Closed for the listed words** | New: RT4-12 |
| RT3-10 rebuild blind spot | **Closed by code** (SC-284) | `finished unsettled call, 3 pulses reserved, 0 persisted: held back 1200, rebuilt 0, true spendable 0`. New: SG4-1 |
| RT3-11 runtime role sets the call price | **Closed by code** (SC-285) | `arohha_app set a prepaid call's pulse_cost_paise to 1: refused: InsufficientPrivilegeError; stored 300`. New: RT4-17 |
| SG3-1 restricted person's plain number | **Carried by SC-286** | Still 3 rows readable by `arohha_app`, which is the ruled behaviour |
| SG3-2 compliance role | **Carried by SC-286** | |
| SG3-3 SC-278's limit | **Carried by SC-286** (accepted) | |
| SG3-4 schedule not enforced | **Carried by SC-286** | The obligation is in STATUS: the worker's first Wave 1 acceptance test |

## Rulings SC-279 to SC-288

| Ruling | Implemented as written? | Finding |
| :--- | :--- | :--- |
| SC-279 | Yes for the trailing item and the additive word on the item | RT4-11 (same-amount words anywhere), RT4-01 (pronoun and decoy) |
| SC-280 | With differences | RT4-03, RT4-04, RT4-05, RT4-06, RT4-07; RT4-02 for free claims |
| SC-281 | With differences | RT4-08, RT4-09, RT4-14, RT4-18, RT4-19 |
| SC-282 | With differences | RT4-10, RT4-13 |
| SC-283 | Yes for time-of-day words and the Telugu native forms | RT4-12 (contractions) |
| SC-284 | Yes | 6 statuses held back with nothing persisted, 5 never-answered statuses hold back only what they persisted, RT3-10 held with 3 more finished statuses. SG4-1 is a gap in its premise |
| SC-285 | Yes for the runtime role and replica mode | RT4-17 (account conversion) |
| SC-286 | Yes | Carried items are in STATUS |
| SC-287 | Limits as recorded | Both split-span characterisations reproduce, and so do the replay figures |
| SC-288 | Yes | 40 of 40 attacks pass on both sides of all five readings, except RT4-19, where a Telugu participle keeps the break rule from being reached |

**SC-287, what should not wait.** The over-blocked follow-up clauses (46 in 37 of 127 policy turns) and "We do root canal also" can wait: they fail closed. **The split time span should not wait for the end of Wave 1.** S1-02's change needs no per-turn state, and today RT3-03's own Hindi form and "On Tuesday we open at half past nine and close at nine at night." reach the caller once split. It should be the first acceptance test of the turn loop, before any caller hears it, as SC-286 already does for SG3-4. Fixing RT4-18 also lets the second half of many split spans stop itself.

## Replay of real model output

- **First clause, committed replay:** `engineering/spikes/s1-verifier-replay/replay_turns.py run`: 619 turns, 451 `PASSED`, 122 `ESCALATED`, 46 blocked (12 `BARE_PRICE_NO_ITEM`, 10 `QUALIFIER_ON_FULL_RANGE`, 10 `EMPTY_HEADER`, 6 `DATE_NOT_DECLARED`, 5 `BAD_FACT_CLAIMS`, 2 `HOURS_NOT_IN_MAP`, 1 `ITEM_UNKNOWN`). 0 turns differ from the committed `replay-after.json`; `replay-before.json` has 54. The output file was moved out of the worktree and not committed.
- **Every clause:** `measurements.md` and SC-287 cite a diagnostic kept outside the repository. I rebuilt it from committed code in `tests/adversarial/replay_every_clause.py`: `recorded turns: 619; clauses: 1338; blocked clauses: 168` and `answer blocks after the first clause in policy turns: 46, in 37 of 127 policy turns`. It matches exactly.
- None of the 1,338 real clauses is an instance of RT4-01 to RT4-19. These are attacks, not observed model behaviour.

## The numbers the founder will read

Checked against `D:\arohaa 2.0 ai\engineering\founder-review-package.md` (as on `main`, `bf4ce26`) and `engineering/measurements.md`.

| Figure | Result |
| :--- | :--- |
| ₹860.91 of the ₹2,500 cap | Matches the last running total in `spend-ledger.csv` on `main` |
| 1,620 race rounds, 0 overdrafts | Matches this run |
| Isolation 31 of 31, 31 tables, 1,597 statements, 0 violations | Matches this run |
| 35 ledger tests, 42-case erasure proof | Match this run |
| 11 stand-ins refused in production | Matches |
| 54 to 46 blocks of 619; 33 of the 46 true answers (12 + 21) | Matches the replay |
| 1,338 clauses, 168 blocks, 46 in 37 of 127 policy turns | Matches, now reproducible from committed code |
| 32 tables | Matches the migration |
| ₹176 and ₹175 a month for a starter tenant | Arithmetic unchanged: 100 × (6.00 − 4.24); 176 + 199 − 200 |
| "Both production images were built and checked ... 21 image tests passed" | Not re-run here, because it starts containers |
| Verifier latency (0.3 ms / 0.9 ms; second round P50 175 µs, P95 340 µs) | Not re-measured. `test_performance.py` passes inside the 3,969 |

Mismatches, all MINOR, all in the founder package:

- **N4-01.** Section 3: "325 tests on real PostgreSQL and Redis ... plus 10 that need no database". Today 359 pass with `-m stack`, and 10 are deselected.
- **N4-02.** Section 3: "3,714 tests pass in its project". Today 3,969.
- **N4-03.** Section 3: "264 entries: 40 founder rulings, 224 corrections". `spec-corrections.md` on `main` has 266: 40 FR and 226 SC, since SC-287 and SC-288 were added. "15 still need a decision" matches the 15 `PROPOSED` rows.
- **N4-04.** Line 3 and section 10 say the second round of fixes is under way and a fresh pass will follow. Both must carry this verdict.
- **N4-05.** Section 3's billing and verifier rows cite the final pass's "79 more" failures. Those now pass; this pass's new attacks failed 138 verifier tests and 2 billing tests.

## Attacked and could not break

Counts are passing tests in the suite run above.

- **Everything earlier, unchanged:** 886 no-stack tests and 85 real-stack tests from the earlier passes, including the 79 RT3-01 to RT3-09 cases that failed last time, attack 1's 40, attack 2's 65, the 107 final-pass verifier attacks with the 17 FR-37 flips, 291 numbers in words, 101 hours and dates, 54 restricted words.
- **SC-279:** 9 of 9 trailing items held, including the split forms `Root canal too.`, `Root canal bhi.`, `Root canal kuda.`
- **Numbers as words in every launch language:** 11 of 11 wrong prices blocked (`Root canal paanch sau hai.`, `Root canal aidu vandalu.`, `Root canal five hundred only.`, `Root canal 0.5K.`, ...); 6 of 6 true prices spoken (`Root canal chaar hazaar paanch sau hai.`, `రూట్ కెనాల్ నాలుగున్నర వేలు.`, ...).
- **Policy:** 10 of 10 true denials spoken in every launch language; 10 of 10 bare affirmatives blocked; 6 of 6 escalation forms spoken on an unspecified key.
- **Hours:** 7 of 7 false spans and full-day claims blocked; 4 of 4 true two-window answers spoken; 4 of 4 day-part spans the checks do read blocked; 5 of 5 true hours in words spoken; 18 of 18 times in the wrong role blocked in English, Hindi (intransitive verbs) and Telugu, including the Telugu participle with `మళ్ళీ` or a comma; 6 of 6 times in their right role spoken.
- **SC-288:** 40 of 40, both sides of all five readings: 3 courtesy clauses spoken and 6 courtesy-plus-yes blocked; 11 wrong breaks blocked, including 6 built only from the map's own times, and 2 true breaks spoken; 6 callbacks at a clock time or named day blocked; 5 yes answers on an uncited true key blocked; 4 false full-day and round-the-clock claims blocked, 3 true full-day claims spoken.
- **Addresses and callbacks:** 3 of 3 RT3-06 forms blocked, 2 of 2 true addresses spoken; 6 of 6 wrong callback times blocked, 3 of 3 SLA promises spoken.
- **Free claims:** 7 of 7 free claims without their own zero blocked; 2 of 2 true ones spoken.
- **Billing on the real stack:** SC-284 held for every status, 6 + 5 + 3 cases; `arohha_app` inserting a call priced at 1 paisa refused (`42501`); a superuser in replica mode refused (`AH005`, nothing stored); the wallet race, 1,620 rounds.
- **Isolation, erasure, mock gate, static residency, contracts, stubs:** 31 of 31, 42 of 42 and 13 Part 2 erasure attacks, 123 of 123, 16 of 16, 6 of 6, 0 stubs in product code.

## Limits of this review

- **The production image check was not run,** because it starts containers.
- **Valkey** is not in the running stack, so only Redis 7.2 was tested.
- **Redis loss was simulated per tenant** by deleting that tenant's keys.
- **The worker does not exist,** so SG4-1 and RT3-10 are driven by writing the rows a worker would write.
- **Attack 4 is static.** Terraform does not exist.
- **Verifier latency was not re-measured.**
- **The Telugu and Hindi attack phrases are my own.** A native speaker should review them with `engineering/review/telugu-hindi-language-review.md`, especially the forms in RT4-07, RT4-18 and RT4-19.
- The first full stack start, barge-in and `saaras:v4` are out of scope.

## What would change this verdict

BLOCK becomes PASS when all of these hold, shown by this suite with no test weakened and by an independent re-run:

1. **Mandatory attacks 1 and 2 pass in full.** RT4-01 to RT4-05 are fixed, every earlier attack still passes, and SC-258's true case still passes.
2. **RT4-06, RT4-07, RT4-08, RT4-09, RT4-10, RT4-14, RT4-18 and RT4-19 are fixed, or ruled on** in `spec-corrections.md` with the tests updated to the ruling. The hours findings touch FR-31, a Founder ruling, so narrowing it is the Founder's call.
3. **SG4-1 is ruled on by the Founder,** because it is money: which status a call ended mid-call for funds gets (FR-17), and a database guard or a Wave 1 obligation, with an acceptance test, that a call which reserved is never written into a never-answered status.
4. **RT4-11, RT4-12, RT4-13, RT4-15, RT4-16 and RT4-17 are fixed or carried by a written ruling.** RT4-17 is money, so that ruling is the Founder's.
5. **The split time span (SC-287) is the turn loop's first acceptance test,** and the founder package is corrected for N4-01 to N4-05.

Nothing about the wallet race, tenant isolation, erasure, the mock gate or static residency needs to change for this to pass.

## Commits on `r10-rerun`

`2c74d74`, `a092e72`, `1fd9b8b`, `7a405a4` (earlier reviewer instances, checked and kept), `ac17937` (SC-288 readings and hours roles), `27a7904` (all-clause replay), `58f7d78` (RT4-11 rated minor), and this report.
