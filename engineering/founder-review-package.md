# Founder Review Package: Phase 0

**Status on 2026-11-11:** all measured numbers are final. The Red-Team's re-run on the second round of fixes was BLOCK (section 10). **You accepted Phase 0 on 2026-11-11** with attacks 1 and 2 carried into Milestone 1 (FR-42), and approved all four decisions in section 11. Your rulings are recorded as FR-19 to FR-45.

## 1. Where things stand

Phase 0 is built and tested on this computer. Nothing has been deployed, no real phone call was placed, and no real WhatsApp or payment traffic was sent. Test calls to Vertex AI, Sarvam and Cartesia cost ₹860.91 of the ₹2,500 cap.

The product can be built, but three of the specs' assumptions do not hold: the 655 ms target, the ₹1.60 cost per minute, and the outbound phone numbers.

## 2. The three assumptions that failed

### 2.1 The 655 ms response target

**What happened.** From the moment the caller stops speaking to the first spoken word, P50 is 1.96 s and P95 is 4.6 s, against 0.655 s and 0.92 s. No configuration met it, and the best case was still more than double the target.

**Where the time goes** (P50 / P95):

| Stage | Seconds |
| :--- | ---: |
| Turn detection, when it works | 0.32 / 0.35 |
| Turn detection, when it falls back to silence | 3.24 / 3.28 |
| Speech to text | 0.15 / 0.27 |
| Gemini to the first clause | 0.87 / 1.19 |
| Verifier | 0.0003 / 0.0009 |
| Text to speech, first audio | 0.23 / 0.41 |

The specs budgeted 0.19 s for Gemini's first token. It measured 0.68 s. The fallback hits 44% of turns overall, and 80% of Telugu and 85% of Tenglish turns.

**What I recommend, in order:**
1. Fix end-of-turn detection for Telugu and Tenglish first. It is the largest single gain, about 2.9 s on most turns in those languages.
2. Start Gemini on a stable partial transcript, and open with a short verified clause. Estimated from measured turns: 1.10 s P50, 1.43 s P95.
3. Play a cached filler when the turn ends. It starts at about 0.32 s and hides the wait, though how well it hides it is a judgement.
4. Set a new working target for the real answer, about 1.1 s P50 and 1.4 s P95, and check it in Milestone 1 on the real pipeline. Those are estimates. This is your decision, and 655 ms stays the target until you change it.

**Your rulings (FR-20, FR-21, FR-29, ADR-008):** on Indic calls, sentence-final markers (`undha`, `entha`, `cheppandi`, `kavali`, `andi`, `kya`, `hai`, `bataiye`) with Silero VAD at 350 ms of silence, for a turn close of about 400 to 450 ms, and a 650 ms silence fallback when there is no marker; filler at 320 to 450 ms when generation exceeds 450 ms; verified first clause at P50 ≤ 1,150 ms and P95 ≤ 1,850 ms on the laptop, and P50 ≤ 850 ms in Mumbai.

**A shorter control header is worth doing but is not the fix.** Shortening it to claims only saved 19 to 40 ms at P50. The whole header costs 131 to 154 ms, so removing it entirely would still leave P50 at about 1.5 s or more. The header format is also a frozen contract, so a change goes through the Chief Architect.

### 2.2 ₹1.60 per minute

**What happened.** Measured and published prices give ₹3.02 to ₹4.24 per minute on the two models with automatic caching, at an assumed 4 turns per minute and before GST. Doc 05's 73% margin does not exist.

| Model and cache | Cost, ₹ per minute | Margin at ₹6.00 |
| :--- | ---: | ---: |
| `gemini-3.5-flash`, implicit | 4.24 | 29% |
| `gemini-3.5-flash`, explicit | 3.16 | 47% |
| `gemini-3.5-flash-lite`, implicit | 3.02 | 50% |
| `gemini-3.5-flash-lite`, explicit | 2.58 | 57% |

Sarvam's published text-to-speech price is ₹2.00 per 1,000 characters, four times Doc 05's figure. That and the LLM are most of the difference.

**What I recommend:**
1. Launch on `gemini-3.5-flash` (ADR-002). Flash-Lite is cheaper, but its first token took over 2 s on 36 of 103 turns, against none for Flash, and the verifier blocked more of its answers.
2. Move busy tenants to explicit caching (₹3.16, 47%) once the cache manager exists.
3. Do not buy the two GPUs at launch: ₹3,70,092 per month.
4. Replace Doc 05's figures and the 65% margin flag in Doc 09, which would trip on every tenant.
5. Rule on GST (SC-075). If ₹6.00 includes it, every margin above falls by ₹0.92 per minute.

**Your rulings (FR-23, FR-24, FR-28, FR-34, FR-35, FR-36, ADR-002, ADR-010):** `gemini-3.5-flash` with implicit caching is the default for SMB tenants below 510 billed minutes a month. Explicit caching applies at or above that, once Wave 1 confirms its P95. Flash-Lite is selectable per tenant where latency matters less. The shared pool is ₹0 on the starter pack, and a dedicated number carries a ₹199 monthly fee, waived at 300 billed minutes. The low-margin alert is 22% on implicit-cache tenants and 40% on explicit-cache tenants. No GPUs at launch. ₹6.00 is exclusive of GST. Doc 05's table is replaced in `spec-corrections.md`.

**What that means.** The default costs ₹4.24 a minute, a 29% margin. A starter tenant at 100 minutes earns ₹176 a month on the shared pool and ₹175 with a dedicated number. With explicit caching, the S2 first-clause P95 was 2.6 s, above your 1,850 ms target, so that tier needs checking on the real pipeline in Wave 1. At the 510-minute switch the cache storage cancels the saving, so the all-in cost is still about ₹4.24 and reaches ₹3.16 only as volume grows. The 40% alert is therefore measured before storage. Flash-Lite's first token had a P95 of 18.2 s and 7.9 s in the two runs that measured it.

### 2.3 Outbound numbers

**What happened.** 1600 is only for Government and BFSI. 1601 is open only to Utilities and Logistics or Courier so far. Clinics, coaching institutes and D2C brands cannot get either, so Doc 01's three outbound playbooks do not work as written. The 140-series on Plivo needs a telemarketer entity registered in Mumbai or Karnataka, and the company is in Hyderabad.

**What I recommend:** launch inbound first (SC-201). Keep outbound behind the compliance gate until a telecom lawyer and Plivo confirm a route.

**Your rulings (FR-25, FR-30, ADR-010):** inbound first on native call forwarding and dedicated Plivo numbers. 1600 for BFSI and Government. 1601 for verified Commercial/Service, Utilities and Logistics entities, as TRAI permits and Plivo confirms. Today TRAI has opened 1601 only to Utilities and to Logistics and Courier, so Commercial/Service entities wait until it notifies them. The compliance gate still applies to anything that dials.

## 3. What exists

| Piece | State | Evidence |
| :--- | :--- | :--- |
| Spec audit and your rulings | Done | 273 entries: 45 founder rulings, 228 corrections. 15 still need a decision (section 11) |
| Vendor reality check (6 reports) | Done | Official sources, dated 2026-11-08 |
| Monorepo, CI, local test system | Done, except a full-system start | CI, web builds, partial stacks proven |
| Contracts | Frozen with a checksum lock | The lock catches drift. A change with a rewritten lock would still pass, so only the Chief Architect may change a contract |
| Database (32 tables) | Done | 359 tests on real PostgreSQL and Redis, including the 31 isolation tests, plus 10 that need no database |
| Live billing engine | Both earlier money holes are closed. You ruled on the two remaining gaps (FR-43, FR-44), built in Milestone 1 | The wallet race passes: 1,620 independent rounds on real Redis, 0 overdrafts. The authors' earlier 400 rounds also covered Valkey, which was not re-run |
| Price and policy verifier | **Accepted into Milestone 1 over the Red-Team's block (FR-42)** | 3,969 tests pass in its project. Every earlier attack now fails to get through (971 earlier tests pass), but the re-run's new attacks found 138 more (section 10). They stay in the suite as tracked failures until the templates close them (FR-41, SC-289). On 619 real model answers, blocks fell from 54 to 46, and 33 of those 46 are true answers (FR-38) |
| Tenant isolation | Proven on real PostgreSQL | 31 of 31 tests, 31 tables, 1,597 attack statements, 0 violations. Deliberately broken policies on a scratch copy are all caught |
| Consent ledger and erasure | Proven on real PostgreSQL | 35 of 35 ledger tests and the 42-case erasure proof. After erasure the data cannot be decrypted and the chain still verifies. `VERIFIED` now requires those checks to pass. The key service and file storage are stand-ins |
| Phone routing | Local only | Real carriers unproven |
| Stand-in vendors and production block | Done | Production refuses all 11 stand-ins. Both production images were built and checked on 2026-11-09: 21 image tests passed, and the gate passed with images required. The images predate the latest fixes, so they are rebuilt and checked again in Milestone 1 |
| Architecture, designs, sprint plan, cost model | Done | `engineering/` |

The compliance work found two real permission gaps in the database, and both are fixed and tested. The app could edit the owner column on one table, though row-level security still refused a move to another tenant. Erasure could not wipe the tool-call records.

It also found that the erasure design left out most of the tables holding a caller's data. Every erasable table now has a recorded decision, nine are wiped, and a test fails if a new one is added without a decision. Fourteen columns can still hold an erased person's data. Milestone 1 adds them to the erasure function, before any real caller's data can flow (FR-38).

## 4. Measured results

Measured from this computer on 2026-11-09, without the phone network. Full tables are in `measurements.md`.

**Caller stops speaking to first spoken word** (`gemini-3.5-flash`, Sarvam, 103 turns):

| | P50 | P95 | Target |
| :--- | ---: | ---: | ---: |
| All turns | 1.96 s | 4.6 s | 0.655 / 0.92 s |
| Turns where turn detection worked (61) | 1.65 s | 2.15 s | |
| After turn detection, to first audio | 1.31 s | 1.84 s | |
| All turns, with the assumed phone legs | 2.04 s | 4.71 s | |
| Estimate from a Mumbai server | 1.90 s | 4.54 s | |

**Verifier on real model answers:** across all S3 runs it blocked 54 of 619 answered turns (8.7%), and 50 of those were turns where a straight answer was expected, so those callers would hear the safe script. Another 23 turns failed because the model call failed, 22 of them with HTTP 429.

**The headline row** uses the run made after the harness corrections. Earlier runs of the same setup are left out of it for that reason, and appear in `measurements.md`.

**Turn detection accuracy** at a 0.2 s stop, 20 cases per language: English 85%, Hindi 80%, Hinglish 75%, Telugu 60%, Tenglish 60%. Telugu recognised only 2 of 10 finished sentences. Audio was synthetic.

**Cartesia** came out faster, but its first-audio time is lower than the network round trip to its server, which should not be possible. I am not relying on those figures. Cartesia is not a production path.

## 5. Not done

| Item | Why | Where it goes |
| :--- | :--- | :--- |
| Barge-in and ducking, under 120 ms | Your ruling FR-19 | Milestone 1, when the voice worker exists |
| Repeat `saaras:v4` latency run | Your ruling FR-19. The one run stopped at 86 of 104 turns | Not measured |
| The whole system started end to end | Never started on this machine, for lack of memory | Milestone 1 |
| Real phone network, carriers, Krisp, Track A normalizer | Not allowed or not built in Phase 0 | Later milestones |
| Mandatory attacks 1 and 2 | The re-run found new phrasings that get through (section 10) | Milestone 1, by templates (FR-41), checked by a fixed attack list (FR-42) |

## 6. Stand-in vendors still in place

WhatsApp, Razorpay, DLT and DND lookup, S3 file storage, AWS key management, Krisp and turn detection, Plivo and LiveKit call control. Gemini, Sarvam and Cartesia also have stand-ins for offline tests, and only the test harnesses call the real ones so far.

## 7. Outside approvals and lead times

No regulator or vendor publishes reliable lead times for most of these.

| Item | Status | Lead time |
| :--- | :--- | :--- |
| Plivo account | India data region and Hyderabad registration confirmed. A read-only lookup on 2026-11-08 showed your India KYC application as accepted (last updated 2026-09-29). Live dialing stays behind the gate until you confirm it (FR-33) | Your call |
| Dedicated numbers | 080 and 022 only; no 040, 011 or 044 today | Unknown for 040 |
| Telecom lawyer's opinion | Not started. Questions are ready in `vendor-check/05-regulatory.md` | Your call |
| Sarvam and Google written India-only terms | Not started | Unknown |
| DLT and A2P declaration | Not started | Not published |
| 140-series | Needs a telemarketer entity in Mumbai or Karnataka on Plivo | Unknown |
| WhatsApp templates and business verification | Not started | Templates up to 24 hours; verification not published |
| Razorpay onboarding, UPI AutoPay pricing | Not started | Not published |
| AWS account and GPU quota | Not started | Not published |

**Honest timeline (my estimate):** Doc 08's 30 days is not realistic. About 8 to 12 weeks to a pilot, with inbound first and the legal answers running in parallel.

## 8. Monthly fixed costs

| Item | ₹ per month |
| :--- | ---: |
| Always-on platform | 1,10,215 |
| 2 always-on GPUs (recommended not to buy at launch) | 3,70,092 |
| Each voice node | 24,534 |
| Each dedicated number | 200 |
| Gemini reserved capacity, if chosen | about 2,79,600 |

Break-even on the platform alone, at `gemini-3.5-flash` implicit, is about 62,600 billed minutes per month.

## 9. Open risks

1. Google has not committed to in-India processing for pay-as-you-go Gemini (SC-132).
2. Sarvam is a single point of failure, with no working India fallback for speech yet, so an outage sends every call to a human.
3. Pay-as-you-go Gemini can be rate-limited. One run had 22 of 104 turns fail with HTTP 429.
4. One complaint-threshold suspension on shared numbers would hit every business.
5. Real carriers may strip the forwarded-from number. Dedicated numbers avoid this at ₹200 a month each.
6. Turn detection fails on most Telugu and Tenglish turns in tests on synthetic audio.
7. Barge-in is unmeasured until Milestone 1.
8. Everything was measured on one laptop.

## 10. Red-Team verdict

**Part 1: BLOCK.** Full report: `engineering/red-team/P0-part1-report.md`. 158 of 775 attack tests failed, and two of the mandatory attacks failed.

| Attack | Result |
| :--- | :--- |
| 1. Cross-item price swap, must block 100% | **Fail.** Direct swaps are all blocked, 19 of 19, but 14 evasions get through |
| 2. Unverified boolean policy | **Fail.** "Is parking free?" answered "Yes, it is" passes with no escalation |
| 4. Data residency, static | Pass for what exists. Terraform is not written yet |
| 5. Mock audit | Pass. All 11 stand-ins are listed and refused in production |
| 3. Wallet race | **Pass.** 25 simultaneous reservations on 300 paise: exactly 1 succeeds and the balance ends at 0, across 500 rounds. 1,620 rounds in all, with 0 overdrafts |

Eight findings are blockers. Examples: a wrong price passes if a cited fact happens to hold the same digits; "Root canal ki veyyi avutundi" passes because the number word is dropped; "open from 9:30 AM to 9 PM" hides the afternoon closure.

It also blocks true answers. "We are open until 9 PM" is blocked, and so is a Hyderabad door number like `8-2-293`.

What held: direct price swaps, header forgery, prices inside a range, the mock gate, data residency, and no stubs in product code.

**Part 2: BLOCK.** Full report: `engineering/red-team/P0-part2-report.md`. 11 of 73 attack tests failed, all real findings. The wallet race, whole-paise billing, double entry, top-up replay and tenant isolation all held. The authors' isolation proof and the core erasure mechanics reproduced exactly.

- **Blocker.** If Redis is lost while a worker's saving of its reservations is two or more renewals behind, the rebuilt balance comes out too high, and a prepaid wallet reached -₹3.00. It is rare, needing database writes to have stalled for about 30 seconds, but the design promised it could never happen. The fix makes the promise true without accepting any overdraft (SC-266).
- **Two major findings.** A prepaid account could be rated at something other than ₹6.00 a minute (SC-267). An erasure could be marked verified with no checks run (SC-268).
- **Smaller findings and gaps.** Each has a fix or a written ruling (SC-269 to SC-274).

**Final pass: BLOCK.** Full report: `engineering/red-team/P0-final-report.md`. All 158 and 11 earlier failures are closed, and the code was read to confirm it. New attacks on the fixes failed 81 of 971 tests.

- **Price swap, policy, hours.** "Consultation is ₹500, root canal too" passes. "Is parking free?" answered "It is available" passes, while a correct "No." is blocked. Separate open and close verbs in Hindi and Telugu, and "open all day", hide the afternoon closure.
- **Money.** A finished but unsettled call with no saved pulses is invisible to the balance rebuild, and a prepaid wallet reached -₹3.00. The app's database login could also set a prepaid call's pulse price to 1 paisa.
- **Mandatory attacks.** Wallet race, residency (static) and mock audit pass. Price swap and policy fail on the new cases.

These 81 failures are now closed: the verifier checks were changed to fail closed (SC-279 to SC-283), and the billing path and pulse price were fixed (SC-284, SC-285).

**Re-run, 2026-11-10: BLOCK.** Full report: `engineering/red-team/P0-rerun-report.md`. Every earlier finding is closed, and all 971 earlier attack tests pass. New attacks failed 140 of 1,292 tests.

| Attack | Result |
| :--- | :--- |
| 1. Cross-item price swap | **Fail.** 29 new cases get through, for example "It is ₹500 like consultation" for a root canal, and "It is free" citing a different item's ₹0 price |
| 2. Unverified boolean policy | **Fail.** 40 new "yes" answers get through, for example "Yes we will call you back" beside an unconfirmed policy, and "There is parking not far away". 4 correct "no" answers are blocked |
| 3. Wallet race | **Pass.** 1,620 rounds, 0 overdrafts |
| 4. Data residency | Pass for what exists (static). Terraform comes later |
| 5. Mock audit | Pass. 11 stand-ins listed and refused in production |

Also found: hours phrasings that hide the afternoon closure (in English, Hindi and Telugu), and two money gaps that need your ruling: a call that ran out of funds mid-call can be recorded as never answered, and switching an account to prepaid while calls are unsettled leaves them at the old price.

The pattern across four passes is the main finding: each round of fixes closes what it targets, and the next round of attacks finds new phrasings (158, then 79, then 138 verifier failures). Checking free-form AI speech after the fact cannot be made complete. Section 11 asked you how to end this.

**Your decision, 2026-11-11.** You accepted Phase 0, overriding the re-run's block, which only you can do under Doc 13 (FR-42). Attacks 1 and 2 are carried into Milestone 1, where templates close them (FR-41). Milestone 1 cannot be signed off, and no real caller can be reached, until both pass a fresh Red-Team run that uses a fixed list of attacks agreed before it runs and adds no new attack classes afterwards. The 140 failing re-run tests are kept, unchanged, as tracked failures: CI fails if one starts passing without being taken off the list, or if any other test fails (SC-289).

## 11. Decisions needed from you

**Decided on 2026-11-11, all four as recommended, with two changes of yours:**

1. **Templates (FR-41, ADR-012).** Price, policy and opening-hours answers come from fixed, verified sentence templates filled from the business's own data, in each launch language. The AI picks the answer and the template speaks it, and its free text may contain no number and no policy word. A native speaker reviews the templates. Your change: built as part of Milestone 1, not as the first item of Wave 1.
2. **Phase 0 sign-off (FR-42).** Phase 0 is accepted with attacks 1 and 2 carried into Milestone 1. Milestone 1 cannot be signed off, and no real caller can be reached, until both attacks pass an independent Red-Team run. Your change: that run uses a fixed list of attacks agreed before it runs, and does not invent new attack classes afterwards.
3. **Calls that run out of money mid-call (FR-43).** A new status, `ENDED_LOW_BALANCE`, for a call answered and then ended because the next pulse could not be reserved, billed for the pulses it used. A database guard makes sure a call that reserved any pulse can never be recorded as never answered.
4. **Switching an account to prepaid (FR-44).** The database refuses the switch while the account has unsettled calls, and the switch is retried after they settle.
5. **Wave 1 replaced (FR-45).** Milestone 1, defined in `engineering/milestone-1-plan.md` and your new project instructions, replaces Wave 1.

**The fixed list** is the review checklist in `engineering/milestone-1-plan.md`. Its first two items are attacks 1 and 2, run with the existing adversarial tests and the template cases written down before the review. "No real caller" is read as no one beyond you and your invited testers, so test calls to Arohha's own number go ahead, and the number is not published until the review passes (scope notes on FR-42).

**Decided on 2026-11-09:** the latency targets (FR-20), Indic turn detection (FR-21, FR-29), model and caching policy (FR-28), no GPUs at launch (FR-23), GST on top (FR-24), inbound first and number eligibility (FR-25, FR-30), test timing (FR-26), the start of Wave 1 once the Red-Team passes (FR-27), the verifier's number and anaphora rules (FR-31), test spending across the waves (FR-32), and keeping Plivo gated until KYC is confirmed (FR-33).

**Decided on 2026-11-10:** starter-pack number pricing (FR-34), the 510-minute cache switch (FR-35), the A04 margin alert (FR-36), aligning test expectations (FR-37), the Wave 1 priorities (FR-38), the ₹199 fee when a carrier forces a dedicated number, with the tenant told upfront (FR-39), and holding Wave 1 for your go-ahead (FR-40).

**Still open, none of which holds up Milestone 1:**
1. Ask Plivo about per-tenant KYC (SC-180). When your KYC and numbers are live, confirm it and live dialing can be switched on (FR-33).

**Before any real caller's data flows** (these do not block the build):
- Google's written India commitment, or reserved capacity (SC-132).
- Sarvam's signed India-only terms (SC-140).
- Plivo's written answer on where Indian call logs are stored (SC-171).
- Whether Krisp's licence traffic is an acceptable exception (SC-164).
- A lawyer on live tap (SC-039, SC-214), retention and erasure (SC-040, SC-207), the consent purposes (SC-236), open-weight licences (SC-152), and five new erasure questions (ADR-007 section 12, Q11 to Q15): does an opt-out survive erasure, does erasure reach a trained model, is deleting a shared lead file acceptable, must audit rows holding no personal data still be erased after a year, and which reasons are lawful for reading a restricted person's number.

**Later:**
- Whether webhook destinations must be in India (SC-091).
- Enterprise SIP security (SC-156).
- Plivo Enterprise above 50 concurrent calls (SC-179).
- WhatsApp's data exception (SC-212).

## 12. How the build runs after this

Under FR-45, Wave 1 is replaced by Milestone 1, the first real call on Arohha's own number, as set out in `engineering/milestone-1-plan.md` and your new project instructions. It includes the templates (FR-41). One agent works one task per session, and Milestone 1 ends with one independent review against the plan's fixed checklist.

Earlier plan, kept as a record: under FR-19, Sprints 1 to 4 became three waves: Wave 1 backend API and voice worker, Wave 2 all 14 web pages, Wave 3 connectors, chaos tests and pilot, with at most 2 agents at once.
