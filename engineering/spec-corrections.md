# Spec Corrections

Approved entries override the documents in `docs/`. The documents themselves are never edited.

Each entry gives the document, line, problem, ruling and who approved it. Line numbers refer to the files as committed in `docs/`. "Founder" means the founder approved it in writing. "Chief Architect" means it is a technical ruling under the authority the founder delegated for conflicts that do not involve money, law or compliance. "PROPOSED" means it needs a founder decision and does not yet override anything.

## A. Founder rulings

| ID | Document and line | Problem or topic | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| FR-01 | Docs 01:35, 05:4, 05:10-12 | Retail price | ₹6.00/min, exactly 300 paise per 30-second pulse, whole paise only. | Founder |
| FR-02 | Docs 06:84, 08:4, 08:10 | Data residency | Audio, transcripts, prompts and inference stay physically in India on primary and failover paths. If a layer has no India-based fallback, the call goes to a human under Doc 08 §2, never abroad. | Founder |
| FR-03 | Docs 03:11-13, 07:138 | Claim binding | Every spoken price is bound to an `item_id` and every policy claim to a `policy_key`. | Founder |
| FR-04 | Docs 01:49, 04:9-28, 09:80 | Call forwarding | Forwarding uses phone settings, carrier apps or a dedicated number. USSD is only a hidden legacy option. | Founder |
| FR-05 | Docs 09:115, 11:13, 11:36-45 | Fine-tuning | LoRA training targets open-weight models only. | Founder |
| FR-06 | Doc 13 | Governance | Doc 13's roles, veto rules and stop gates apply. | Founder |
| FR-07 | Docs 02:16, 02:36, 04:70, 05:25, 08:14, 09:104, 12:74-77 | Primary telecom vendor | Plivo replaces Exotel as the primary CPaaS and SIP trunk provider across all specs, adapters and schemas. Doc 01:80 is unchanged, because a customer's own Exotel contract on BYOT is the customer's trunk and not our vendor. | Founder |
| FR-08 | Docs 02:20, 09:114, 10:85, 11:8, 11:12 | Cartesia exception to FR-02 | Cartesia stays alongside Sarvam Bulbul in the voice pipeline and the Phase 0 latency benchmarks. Cartesia API calls are allowed for voice benchmarking and opt-in voice comparison. Sarvam stays the default India-sovereign voice engine. See the scope notes under this table. | Founder |
| FR-09 | Docs 01:41, 01:50, 06:60-71, 09:66, 12:105-107 | WhatsApp | Build the full WhatsApp bridge logic, webhook handlers, database tables and dashboard UI, but do not connect to Meta's live API. WhatsApp stays on a local mock adapter tagged `MOCK_PROVIDER_NOT_FOR_PROD` that logs outbound and inbound cards to our database and UI inspector. | Founder |
| FR-10 | Docs 08:36-42, 02:17, 12:109-113, 06:38 | Vendors not connected in Phase 0 | AWS Mumbai, Krisp, Razorpay and DLT registration stay behind tagged mocks for Phase 0. LiveKit runs locally through Docker. | Founder |
| FR-11 | Founder's Phase 0 brief | Phase 0 test spending | Real API tests are allowed against the founder's Vertex AI (`asia-south1`), Sarvam and Cartesia keys, with a hard cap of ₹2,500 total. Tests run from this computer, with network ping recorded separately from server processing time. Ask the founder before creating any GCP VM (`e2-medium`, `asia-south1`, deleted right after the test). No paid GPU instances in Phase 0. | Founder |
| FR-12 | Docs 01:10, 01:47, 09:34, 09:75, 11:23-24 | Launch languages | Spoken call languages at launch are Telugu (`te-IN`), Hindi (`hi-IN`) and English (`en-IN`), including Tenglish and Hinglish code-switching. Tamil is the immediate next expansion. Document and brochure ingestion accepts all 8 languages in Doc 01:47. The number-word normalizer, restricted-word detector and Honest AI Disclosure scripts are built for `te-IN`, `hi-IN`, `en-IN`, Tenglish and Hinglish. | Founder |
| FR-13 | Docs 01:50-51, 06:60-71, 09:45-46, 09:66 | "Needs You" and 160-series bridge against the mock | The escalation loop and missed-call bridge are built end to end against the local WhatsApp mock. A triggered card appears immediately in the Customer Dashboard (P02 and P04) and can be replied to inside the web UI. The payload builder still implements the one-line PII-masked summary format, so it is compliant when WhatsApp goes live: no audio, transcript, caller name or full number. | Founder |
| FR-14 | Doc 12:38 | Local machine limit | This computer has 8 GB RAM. `docker-compose.local.yml` sets strict memory limits (`mem_limit`) on PostgreSQL, Redis and LiveKit. Heavy tests and agents run one at a time. | Founder |
| FR-15 | Doc 13:10 | Brevity tools | The anti-brevity rule is in the root rules file and every role definition as a backup safeguard. | Founder |
| FR-16 | Founder's Phase 0 brief | "Needs You" loop | During the call the AI tells the caller it has noted the question for the owner and confirms the caller's WhatsApp or phone number. Within 2 seconds after the call, write the `needs_you_escalations` row and send the owner an interactive WhatsApp message with quick replies. When the owner replies, send the customer a polite confirmation in their language and, if the owner approves, update the Fact-Graph and recompile the cache. | Founder |
| FR-17 | Doc 05 §3, Founder's Phase 0 brief | Live call billing | Reserve the first pulse at call start. If a prepaid wallet cannot cover it, do not start the LLM or TTS: bypass to the owner's fallback number, or end the call and alert the owner on WhatsApp. Renew at 25 s, 55 s, 85 s and so on. If the next pulse cannot be reserved, tell the LLM to wrap up in one sentence and confirm details on WhatsApp. At call end, return unused reserved paise and write the immutable journal entry through a reliable path outside the call loop. | Founder |
| FR-18 | Docs 04:54, 05:41-42, 10:12, Founder's Phase 0 brief | Redis keys | `diversion:e164:<number>`: hash, 24 h write-through, holding tenant, active Fact-Graph, cache name, voice model and prosody. `wallet:{<tenant>}:bal`: integer, persistent and synced. `call:{<tenant>}:lease:<call>`: hash, auto-renewed, holding reserved pulses, turn count and worker address. `phoneme:lex:<tenant>`: hash, 12 h. `circuit:vendor:<layer>`: string, 60 s. Multi-key Lua scripts use the `{<tenant>}` hash tag for same-slot execution. | Founder |
| FR-19 | Doc 08 §4, Doc 13:14, founder's message of 2026-11-09 | Close of Phase 0 and the build sequence | The repeat `saaras:v4` latency run and the P0-S5 barge-in audio experiments are dropped from Phase 0. Live barge-in is verified in Wave 1, once the voice worker is wired up. Sprints 1 to 4 are built as three waves: Wave 1 backend API and voice worker, Wave 2 all 14 web pages, Wave 3 connectors, chaos tests and pilot. Automated tests in the waves run in under 30 seconds, with at most 2 agents in parallel. Every wave still ends with an independent Red-Team sign-off and stops for the founder's written approval before the next wave. Wave 1 starts only on the founder's go-ahead. | Founder |
| FR-20 | Docs 02:4, 02:22, SC-001, founder's rulings of 2026-11-09 | Latency targets | Replaces P50 ≤ 655 ms and P95 ≤ 920 ms as the working targets, after Phase 0 measured 1.96 s and 4.6 s. **Perceived start:** a pre-cached micro-backchannel or filler plays at 320 to 450 ms when turn generation exceeds 450 ms. **Verified first factual clause:** on this laptop and in local development, P50 ≤ 1,150 ms and P95 ≤ 1,850 ms, with a P50 target of ≤ 850 ms once co-located in Mumbai (`ap-south-1`). Gemini starts early on stable partial ASR where safe. See ADR-008. | Founder |
| FR-21 | Doc 02 §1, SC-165, experiment E-06 | Turn detection on Indic calls | Smart Turn is replaced on Indic calls by Silero acoustic VAD with 350 ms of silence, plus final-suffix and particle detection (`undha`, `andi`, `entha`, `cheppandi`, `kavali`, `lo`, `hai`, `kya`, `ji`, `na`), plus Sarvam ASR interim stability, so Telugu and Tenglish turns close in under 400 ms instead of timing out about 2.9 s later. See ADR-008. Amended by FR-29. | Founder |
| FR-22 | Docs 01:29, 02:19, 05:27, ADR-002 | Model tiering | Both `gemini-3.5-flash-lite` (₹3.02 per minute, 50% margin) and `gemini-3.5-flash` with explicit context caching (₹3.16, 47%) are supported through tenant configuration. Routine Surface A SMB calls default to `gemini-3.5-flash-lite` with explicit caching where supported. Replaced by FR-28. | Founder |
| FR-23 | Docs 08:36-42, SC-189 | No GPUs at launch | The 2 always-on `g6e.2xlarge` GPUs (₹3,70,092 per month) are not bought for launch. The launch runs 100% API-first in India, on Vertex `asia-south1` and Sarvam, and uses the Doc 08 §2 telco PSTN human bypass if the primary India APIs fail. See ADR-010. | Founder |
| FR-24 | Docs 05:4, 01:35, SC-075 | GST on wallet top-ups | Retail wallet top-ups are exclusive of 18% GST. A ₹600 top-up plus ₹108 GST is ₹708 paid, and credits 60,000 paise to the wallet, with the full GST input tax credit flow. Net revenue stays 600 paise per minute (300 paise per pulse) against cost of goods of about 302 to 316 paise per minute. Doc 05's unit economics table is replaced in the scope notes below. See ADR-010. | Founder |
| FR-25 | Docs 01:62-68, 06:10-11, SC-181, SC-201 | Launch scope | Launch is inbound first, on native OS call forwarding and dedicated Plivo DIDs, for clinics, coaching centres and SMBs. 1600 and 1601 routes stay gated strictly for verified BFSI tenants. Non-BFSI outbound calls stay gated behind Plivo trunk verification. See ADR-010. Eligibility widened by FR-30. | Founder |
| FR-26 | Doc 12 CI, FR-19 | Test timing in the waves | A fast test subset, under 30 seconds, runs on individual code changes during a wave. The full verifier suite (54 s) and the full 31-test PostgreSQL isolation suite (95 s) run once at the end of each wave, before Red-Team sign-off. See ADR-011. | Founder |
| FR-27 | Doc 08 §4, FR-19 | Start of Wave 1 | The 31st isolation test and the Red-Team's adjudication of the remaining Phase 0 verifier cases are finished first. Once the Red-Team signs off Phase 0, with any verifier edge case fixed first so the Red-Team passes 100%, work proceeds immediately to Wave 1: the full FastAPI backend, a working voice orchestrator worker and end-to-end local stack startup. Work stops at the end of Wave 1 with the Red-Team sign-off report. See ADR-011. The immediate start is replaced by FR-40. | Founder |
| FR-28 | FR-22, FR-20, ADR-002 | Model and caching policy | Replaces FR-22. `gemini-3.5-flash` with implicit caching is the default for all Surface A SMB tenants below 1,300 billed minutes per month. Explicit context caching is enabled only for high-volume tenants at or above 1,300 billed minutes per month, where cache storage is profitably amortized. `gemini-3.5-flash-lite` stays selectable per tenant for cost-sensitive workflows where P95 latency is relaxed. See ADR-002. The 1,300-minute switch is lowered by FR-35. | Founder |
| FR-29 | FR-21, ADR-008 | Turn-end markers and closure | Amends FR-21. `lo` and `na` are removed from the turn-end triggers, because `lo` is a mid-sentence locative postposition in Telugu. Fast turn-end triggers are restricted to true sentence-final interrogatives and honorific closers (`undha`, `entha`, `cheppandi`, `kavali`, `andi`, `kya`, `hai`, `bataiye`) paired with Silero VAD at 350 ms of silence, for about 400 to 450 ms of total turn-close latency. With no sentence-final marker, the turn falls back to a 650 ms acoustic silence threshold. See ADR-008. | Founder |
| FR-30 | FR-25, SC-201, Doc 06:10-11 | 1600 and 1601 eligibility | Widens FR-25. 1600-series eligibility is BFSI and Government entities. 1601-series eligibility is verified Commercial/Service, Utilities and Logistics entities, as permitted by TRAI rules and confirmed by Plivo trunk onboarding. Unverified SMBs stay on inbound first, with native OS forwarding and dedicated DIDs. See ADR-010. | Founder |
| FR-31 | SC-244 to SC-264 | Verifier fixes | **Context-typed numbers.** Currency and price spans (₹500, 500 rupees, veyyi rupayalu) are distinguished from address, plot and door numbers (Plot 500, 8-2-293/82/A), split operating hours (9:30 AM to 1:30 PM and 5:00 PM to 9:00 PM, so an afternoon closure cannot be omitted when full-day hours are claimed), dates and phone numbers. A number in an address must never validate a price claim, and valid Hyderabad door numbers or open and close sub-windows must not be blocked. **Caller-context anaphora.** For boolean and policy questions, the check binds to the caller's question intent together with the AI's polarity and control header, so an anaphoric "Yes, it is" is strictly verified against `policy_claim_map`. **Bare unit words.** Bare Telugu, Hindi and English unit words (`vandha` 100, `veyyi` 1,000, `laksha` 1,00,000, `sau` 100, `hazaar` 1,000, `hundred`, `thousand`) count as numbers even without a leading multiplier (`oka`, `ek`, `one`). | Founder |
| FR-32 | FR-11 | Test spending across the waves | The unspent ₹1,639.09 rolls over. The ₹2,500 total test cap now covers Phase 0 and Waves 1 to 3 together. Wave 1 may run short, targeted real-vendor smoke tests on Vertex `asia-south1`, Sarvam and Cartesia, at 5 to 15 turns per check. See ADR-011. | Founder |
| FR-33 | FR-07, SC-170, ADR-009 | Plivo before KYC | Live Plivo PSTN dialing stays behind the `MOCK_PROVIDER_NOT_FOR_PROD` gate until the founder explicitly confirms live Plivo KYC and number provisioning in `.env.local`. The full Plivo SIP/Zentrunk and webhook adapter is built in Wave 1 and verified by signed webhook and SIP unit tests, so it goes live through a single environment flag. See ADR-010. | Founder |
| FR-34 | Docs 01, 04 §1, 05, cost model section 4 | Starter-pack number economics | Shared ingress pool (Path A and B, native call forwarding) is included at ₹0 per month on the ₹600 starter pack. A dedicated 1-to-1 local DID or VMN (Path C) carries a rental fee of 19,900 paise (₹199 per month), or requires a minimum ₹1,800 wallet top-up. The fee is waived automatically in any month where the tenant uses 300 billed minutes or more. See ADR-010. | Founder |
| FR-35 | FR-28, ADR-002 | Explicit cache switch | The automatic switch to explicit context caching on `gemini-3.5-flash` is lowered from 1,300 to 510 billed minutes per month, subject to Wave 1 confirming that explicit-cache P95 latency stays within target. See ADR-002. | Founder |
| FR-36 | Doc 09:107, SC-144 | Admin A04 low-margin alert | The 65% gross-margin alert is replaced by 22% gross margin for implicit-cache tenants (below 510 billed minutes per month) and 40% gross margin for explicit-cache tenants (510 billed minutes per month or more). See ADR-010. | Founder |
| FR-37 | FR-20 to FR-33, Red-Team suites | Aligning test expectations | Where the 17 verifier tests and 3 billing tests fail strictly because they assert pre-ruling behaviour that FR-20 to FR-33 explicitly changed, those test expectations are updated to assert the approved behaviour, so the Red-Team verifies both the new behaviour and zero regressions. See ADR-011. | Founder |
| FR-38 | SC-265, SC-271, SC-275, SC-277 | Wave 1 priorities | Wave 1 includes wiping or redacting the remaining 14 database columns in the right-to-erasure function, and applies the spelling-generation and system-prompt fixes to clear the remaining 33 false blocks on true Gemini answers. See ADR-011. | Founder |
| FR-39 | FR-34, SC-173, S2-04 | Dedicated number forced by the carrier | A tenant whose carrier strips the forwarded-from number, and who therefore cannot use the shared pool, pays the ₹199 monthly fee for its dedicated number under FR-34. The tenant is told upfront, before being set up. See ADR-010. | Founder |
| FR-40 | FR-27 | Wave 1 start | Replaces FR-27's immediate start. Work finishes Phase 0, merges it to `main` once the Red-Team signs off, reports to the founder and stops. Wave 1 starts only on the founder's go-ahead. See ADR-011. | Founder |

### Scope notes on FR-08 (Cartesia)

Recorded by the Chief Architect so the exception stays as narrow as the founder wrote it:

1. Cartesia is never a failover path. FR-02 still governs failover, so a TTS failure goes to an India-based fallback or to a human.
2. Sarvam is the default voice for every tenant. Cartesia is used only when someone explicitly opts in.
3. Phase 0 benchmarks send synthetic text only.
4. Until the founder decides otherwise, opt-in voice comparison is limited to the Call Lab (P04) and Voice R&D (A06) with synthetic or owner-typed text. Live customer calls do not use Cartesia. Whether live calls may opt in is listed as a founder decision in the review package, because text on a live call can carry caller details out of India.

### Scope note on FR-09 and FR-13 (sprint boundaries)

Doc 08 §4 places the WhatsApp bridge in Sprint 2 and the 14-page UI in Sprint 3, and only Phase 0 is authorized. Phase 0 therefore delivers the WhatsApp mock adapter, its database tables and contract, and the one-line masked summary payload builder. The end-to-end loop and the dashboard UI are tasks in the Sprint 2 and Sprint 3 plan.

### Scope notes on FR-20 to FR-27

**Doc 05 §2 unit economics, replaced (FR-24).** Per billed minute, at 4 LLM turns per minute. Full basis in `engineering/cost-model.md`. Doc 05's Exotel, Gemini 2.5 and price rows no longer apply.

| Layer | Basis | Paise per minute |
| :--- | :--- | ---: |
| Telephony | Plivo local number, 30-second pulses | 37.6 |
| ASR | Sarvam Realtime, all streamed audio | 49 |
| TTS | Sarvam Bulbul v4 Flash, ₹2.00 per 1,000 characters, 640 characters | 128 |
| WhatsApp | Utility message, spread over 2.5 minutes | 4.6 |
| Payment gateway | 2% of the ₹7.08 the customer pays, GST on the fee recovered as input credit | 14.2 |
| Voice workers | One `c7i.2xlarge` at 22 calls and 30% use | 8 |
| **Subtotal before the LLM** | | **241** |
| LLM, `gemini-3.5-flash` with implicit caching, the default under FR-28 | | 183 |
| LLM, `gemini-3.5-flash-lite` with implicit caching, selectable per tenant | | 61 |
| LLM, `gemini-3.5-flash` with explicit caching, at or above 510 billed minutes a month (FR-35), before cache storage | | 75 |
| **Cost of goods** | Flash implicit / Flash explicit / Flash-Lite implicit | **424 / 316 / 302** |
| **Retail price, excluding 18% GST** | 300 paise per 30-second pulse | **600** |
| **Gross contribution** | Flash implicit / Flash explicit / Flash-Lite implicit | **176 (29%) / 284 (47%) / 298 (50%)** |

Fixed monthly costs and explicit-cache storage are separate (SC-189). FR-36 replaces the 65% margin flag in Doc 09:107.

**Chief Architect notes. These record measured facts and do not change the rulings above.**
- FR-21 and FR-29: in E-06, a Silero window of 0.3 s fired at 327 to 369 ms P50 and 0.4 s at 438 to 461 ms, which fits FR-29's allowance of about 400 to 450 ms. Silero alone ended every unfinished sentence early at windows up to 0.5 s, so the sentence-final markers and the 650 ms fallback carry the job of holding a sentence open. `hai` and `andi` can also end a clause inside a longer sentence. Wave 1 reports turn-close time and early cuts per language on the E-06 clips.
- FR-20 and FR-28: FR-20's clause target is measured from the end of the caller's voice to the moment the first factual clause has passed the verifier. S2 measured first-clause P95 of 1,240 ms on Flash with implicit caching, and 2,607 ms on Flash with explicit caching, so the high-volume tier may miss the 1,850 ms P95. Wave 1 measures this on the real pipeline.
- FR-28 and FR-35: an always-warm explicit cache costs about ₹555 per month per tenant. It saves about ₹0.44 per minute on Flash-Lite, which pays back at about 1,300 billed minutes per month, and about ₹1.08 per minute on Flash, which pays back at about 510. At the 510-minute switch the storage cancels the saving, so the all-in cost is still about ₹4.24 per minute. It falls toward ₹3.16 as volume grows. A tenant also needs a prefix of at least 4,096 tokens for explicit caching.
- FR-36: both lines are read against per-minute margin before explicit-cache storage, the basis of the 47% in FR-35. Counting storage, a tenant reaches 40% only at about 1,260 billed minutes a month, so the alert would fire on every tenant between 510 and that. A04 shows storage separately.
- FR-24, FR-28 and FR-34: the 302 to 316 paise in FR-24 no longer describes the default tier, which costs 424 paise per minute. FR-34 removes the ₹24 monthly loss a starter tenant had with a dedicated number.
- FR-34: the ₹1,800 alternative is read as a top-up in that month, and the rental fee as exclusive of GST, like top-ups. A tenant whose carrier strips the forwarded-from number cannot use the shared pool (SC-173, S2-04), and pays the ₹199 under FR-39.
- FR-37: the 17 verifier tests trace to SC-255, SC-256, SC-258, SC-259 and SC-260, and the 3 billing tests to SC-266, which carry out FR-31's instruction to finish those rulings. The Red-Team updates a test only where pre-ruling behaviour is the whole reason it fails. A test showing a real defect stays failing.
- FR-38: where SC-265 and SC-271 define a column as holding no personal data, FR-38 takes precedence and the erasure function also reaches it. Validation on write stays. `audit_logs` is append-only today, so the erasure function needs a narrow exception for `target_id`, `reason` and `metadata`. The 33 false blocks are the 12 in SC-275 and the 21 in SC-277.
- FR-30: P0-V5 found that TRAI has so far opened 1601 only to Utilities and to Logistics and Courier companies, and that further sectors are to be notified separately. "Verified Commercial/Service" entities therefore have no 1601 route until TRAI notifies one, and the gate admits only what the rules allow at the time. Plivo trunk onboarding does not replace the compliance gate in SC-201 to SC-210, which still applies to anything that dials.

## B. Known problems from the founder's brief

### B1. Latency

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-001 | 02:12, 02:14-22 | The budget stops at the LLM's first token. Speech cannot start until the whole 1-line JSON control header and the first spoken clause are generated and verified, and those stages are missing. | The formula gains `T_header`, `T_first_clause`, `T_verify` and `T_normalize`. The target stays P50 ≤ 655 ms and P95 ≤ 920 ms and may not be lowered by any agent. If measurement shows it does not hold, options with numbers go to the founder. FR-20 has since replaced it as the working target. | Chief Architect; Founder (FR-20) |

### B2. Stale or conflicting values

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-002 | 07:74 | `charged_amount_inr: 5.99` is stale and a float. | Replaced by integer `charged_amount_paise`. The example (48 s) is 2 started pulses, 600 paise. | Chief Architect (follows FR-01) |
| SC-003 | 07:138, 03:135 | `allowed_numeric_values` was removed. A flat whitelist is what Doc 03:9 forbids, and session facts have no `item_id`, which FR-03 requires. | Tool results and `dynamic_session_facts` are compiled at injection into a per-call typed fact map. Each value gets a key (`SESSION.<name>`, `TOOL.<tool>.<field>`) that serves as its `item_id` for currency values. The control header must cite that key. | Chief Architect (follows FR-03) |
| SC-004 | 06:84 and 01:3, 10:3 against 08:4, 08:10 | Doc 06 says Mumbai only, Doc 08 allows Hyderabad and Delhi. | FR-02 governs. Any of the 4 Indian regions is allowed. Primary is Mumbai. Failover regions are used only where the vendor check confirms processing stays in India. | Chief Architect (follows FR-02) |
| SC-005 | 01:96 against 02:42, 04:4, 04:54, 04:85, 10:12; 09:68 | SIP lookup is 2.0 ms in one place, 1.2 ms in others, 0.9 ms in another. | Target is P50 ≤ 1.2 ms and P95 ≤ 2.0 ms, measured at the SIP router including the network hop to Redis. A hypothesis until measured. The UI shows the measured value, and Doc 09:68's 0.9 ms is only an example. | Chief Architect |
| SC-006 | 07:18, 07:47, 07:64, 07:67 against 10:181 and all UUID keys | API examples use `fg_` and `call_` IDs that do not match UUID keys. | The database stores UUIDs. The API exposes `<prefix>_<32 lowercase hex>`, a reversible encoding of the same UUID, so no extra column is needed. Doc 07's sample values are illustrative only. | Chief Architect |
| SC-007 | 10:241-259 against 05:88 | `razorpay_mandate_id` is missing from Doc 10. | Added to `billing_accounts`. | Chief Architect |
| SC-008 | 10:296-311 against 06:98 | `dl_template_id` is missing from Doc 10. | Added to `dpdp_consent_audit_ledger`. | Chief Architect |
| SC-009 | 10:274-291 against 09:107 | A04 needs per-unit cost inputs, but only cost totals are stored. The `subpaise` unit is undefined. | `call_cogs_audit` gains `telco_pulses`, `asr_audio_seconds`, `asr_speech_seconds`, `llm_input_tokens_uncached`, `llm_input_tokens_cached`, `llm_output_tokens`, `llm_model_id`, `tts_characters`, `tts_provider`, `infra_worker_seconds`, `whatsapp_templates_sent` and `rate_card_version`. 1 paisa = 10,000 subpaise. | Chief Architect |
| SC-010 | 01:47, 01:10, 09:34, 09:75, 11:23-24 | Launch languages differ. | See FR-12. The voice-note recorder in Doc 09:34 accepts all 8 ingestion languages. | Founder |

### B3. Database

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-011 | 13:62 against Doc 10 | Doc 13 says 22 tables and Doc 10 defines 14. | Both numbers are superseded. The migration has 31 tables: Doc 10's 14, the 11 in SC-012, and the 6 in SC-013. | Chief Architect |
| SC-012 | 10:20-339, 07:39, 07:59, 09:77, 09:85-87 | Nothing stores API keys, webhook endpoints and deliveries, campaigns and leads, integrations, WhatsApp messages, payments, idempotency keys, uploads or audit logs. | Add `api_keys`, `webhook_endpoints`, `webhook_deliveries`, `campaigns`, `campaign_leads`, `integrations`, `whatsapp_messages`, `payments`, `idempotency_keys`, `uploads` and `audit_logs`. | Chief Architect |
| SC-013 | 04:73-74, 06:106, 07:138, 09:70, 09:87; FR-17 | Other features the documents need have no table: per-principal encryption keys for erasure, erasure requests, loopback results, GST invoices, a reliable outbox, tool call logs. | Add `data_principal_keys`, `dpdp_erasure_requests`, `loopback_verifications`, `gst_invoices`, `outbox_events` and `mcp_tool_invocations`. | Chief Architect |
| SC-014 | 10:331-338 | RLS is enabled on 5 tables and has a policy on 1. | Every tenant-owned table has RLS enabled and forced, a policy, and a cross-tenant test. The application connects as a role with no `BYPASSRLS`. The policy reads `NULLIF(current_setting('app.current_tenant_id', true), '')::uuid`, so an unset tenant returns no rows rather than an error or everything. Platform jobs use a separate role. | Chief Architect |
| SC-015 | 10:261-272, 10:296-311, 06:89-108 | The ledger and consent tables are called immutable, but nothing enforces it. | Triggers block `UPDATE` and `DELETE` on `ledger_journal_entries` and `dpdp_consent_audit_ledger`, and `TRUNCATE` is blocked too. Corrections are new reversing entries. | Chief Architect |
| SC-016 | 06:106, 10:309 | `erasure_requested_at` is a column on an immutable table, so it could never be set. | Removed from the ledger. Requests live in `dpdp_erasure_requests`. | Chief Architect |
| SC-017 | 10:91-96 | MOS and voice quality fields default to passing scores. | `mos_overall`, `mos_code_switch`, `mos_8khz_cellular`, `p50_ttfb_ms`, `caller_repeat_ask_rate_pct` and `caller_hangup_under_5s_pct` are nullable with no default. A release gate treats NULL as failing. | Chief Architect |
| SC-018 | 06:100-101, 10:304-305 | `ai_disclosure_played DEFAULT TRUE` and `disclosure_timestamp_ms DEFAULT 0` claim compliance that may not have happened. | No defaults. Both are written from the actual playout event. | Chief Architect |
| SC-019 | 10:39, 10:40, 10:46 | `carrier_operator DEFAULT 'JIO'`, `forwarding_setup_method DEFAULT 'NATIVE_OS_SETTINGS'` and `active_voice_model_id DEFAULT 'vm_ananya_v4'` state things that may be untrue. | Carrier and forwarding method are NULL until known. The voice model default comes from the release gate's current `PRODUCTION_GA` model and is a foreign key to `voice_model_registry`. | Chief Architect |
| SC-020 | 03:22, 10:141, 10:243, 10:315 | `ON DELETE CASCADE` from `tenants` conflicts with immutable and retained records. | Tenants are never hard-deleted. Foreign keys to `tenants` use `ON DELETE RESTRICT`. Offboarding is a status change. | Chief Architect |

### B4. Billing script

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-021 | 05:41-42 | `wallet:bal:{tenant_id}` and `call:lease:{call_id}` hash to different slots and fail with CROSSSLOT on Redis Cluster. | Keys follow FR-18: `wallet:{<tenant>}:bal` and `call:{<tenant>}:lease:<call>`. Tested on a real Redis Cluster. | Founder (FR-18) |
| SC-022 | 05:47 | A missing wallet key reads as 0, so losing Redis would look like every customer has no money. | The script returns a distinct `WALLET_NOT_LOADED` code that triggers a rebuild, not low-balance routing. | Chief Architect |
| SC-023 | 05:60-63 | A retry after a timeout charges a second pulse. | Reservation is idempotent per `(call_id, pulse_number)`. | Chief Architect |
| SC-024 | 05:63 | A 60-second lease `EXPIRE` loses the only record of reserved money if a worker dies. | The lease carries a heartbeat and a long TTL. A reconciler settles abandoned calls from the lease. Decision record ADR-005. | Chief Architect |
| SC-025 | Docs 05, 10; Founder's brief | How balances are rebuilt from the ledger if Redis loses them is undefined. | Spendable balance = ledger balance minus open reservations. Rebuild is defined and tested in ADR-005. | Chief Architect |
| SC-026 | 05:79-83, 10:252 | `wallet_balance_paise`, Redis and the ledger each hold a balance, and which one is true is undefined. | The ledger is the system of record. Redis is the live spendable counter. `wallet_balance_paise` is a reporting copy that is never used to authorize spending. | Chief Architect |
| SC-027 | 05:80-81, 10:249-250 | `pulse_duration_seconds` can change while `pulse_cost_paise` is fixed at rate / 2. | `CHECK (pulse_duration_seconds = 30)`. | Chief Architect (follows FR-01) |
| SC-028 | 05:12-13, 07:72-73; FR-17 | "Unused reserved paise" and the charging rule at call end are not defined. | Billing is per started 30-second pulse with no proration. `billed_pulses = ceil(answered_seconds / 30)`, minimum 1 for an answered call. Unused means a reserved pulse that never started. | Chief Architect (follows FR-01 and FR-17) |

### B5. Verifier gaps

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-029 | 03:65-72, 03:125, 03:142 | Operating hours are promised but have no map or header field. | Compile an `hours_map` (per-weekday windows, holiday overrides, timezone). The header gains `hours_claims`. Spoken opening hours and "open now" are checked against the map and the current IST time. | Chief Architect (follows FR-03) |
| SC-030 | 03:132, 02:81 | Numbers spoken as words bypass digit parsing. | Every clause passes a deterministic number normalizer before checking. It covers digits in Latin, Devanagari and Telugu script and number words in `en-IN`, `hi-IN`, `te-IN`, Tenglish and Hinglish, in native and Roman script, including compounds and Indian forms such as "paanch sau", "aidu vandalu", "dedh hazaar", "twenty-four hundred", lakh and crore. Any numeric-looking token that cannot be parsed fails closed. | Chief Architect (follows FR-03, FR-12) |
| SC-031 | 03:11, 03:98-100, 03:133 | Prices inside a range have no rule. | For a `RANGE_REQUIRES_INSPECTION` item the AI may say the full range (both bounds) or one bound with a "from" or "up to" qualifier. Any other number, including one inside the range ("around 5,000"), is blocked, because it reads as an exact quote the Fact-Graph does not hold. | Chief Architect (follows FR-03) |
| SC-032 | 03:11, 03:90, 03:132, 03:135 | Durations, dates, addresses, callback times and everyday counts have no rule, so legitimate numbers either trip the verifier or pass unchecked. | Durations must match `duration_mins` of the cited item. Dates and weekdays must come from the hours map, a session fact or a tool result. Addresses, pincodes and phone numbers must match the Fact-Graph or a session fact, or be the caller's own number being read back. Callback promises must equal `callback_sla_minutes`. A short per-language allow-list covers idioms such as "ek minute" and "okka nimisham". Everything else fails closed. | Chief Architect (follows FR-03) |
| SC-033 | 03:137, 13:51 | Restricted-word detection is English only. | Detection covers parking, insurance, discount, home visit, free and credit (udhaar) in `en-IN`, `hi-IN`, `te-IN`, Tenglish and Hinglish, in native and Roman script. | Chief Architect (follows FR-03, FR-12) |
| SC-034 | 03:133, 03:125 | The LLM can lie in the header: cite the right number against the wrong item, and name the item in a way the verifier does not recognize. | The verifier adds three checks. Items are matched in text using names, synonyms and generated Telugu and Devanagari spellings. A number near a named item must belong to that item. If the caller's last turn named an item, the header must cite that item for any price quoted. Red-Team attacks this directly. | Chief Architect (follows FR-03) |
| SC-035 | 03:132 | The check says "in Redis/PostgreSQL", but a network call cannot meet the 0.5 ms target. | The verifier uses an in-memory snapshot loaded at call start. No network in the speech path. | Chief Architect |
| SC-036 | 03:122, 03:125 | Missing, malformed or endless headers are not covered. | Absent or invalid JSON, or no newline within 512 bytes, is treated as a verifier failure. Header fields with no claims are omitted to save generation time. | Chief Architect |
| SC-037 | 13:104 against 03:137 | Doc 13 expects "Is parking free?" to escalate when `parking_available` is false, but Doc 03 only trips on an affirmative claim. | `false` plus a correct "no" is allowed with no escalation. `false` plus an affirmative claim trips the verifier and escalates. `UNSPECIFIED_ESCALATE` always escalates. | Chief Architect |
| SC-038 | 03:74-75, 03:137 | `parking_available: true` says nothing about whether parking is free, so "free" must not ride on it. | A "free" claim needs its own policy key or an explicit price of zero. Otherwise it trips. | Chief Architect (follows FR-03) |

### B6. Compliance

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-039 | 09:120-122 | Live tap and whisper have no consent, disclosure, staff-access or audit rules. | Proposed: recording and monitoring disclosure in the opening line, access limited to named QA and compliance roles, a stated reason for each session, time-limited sessions, an audit row for every start, stop and whisper, whisper text subject to the same verifier, and no tap on tenants that have not opted in. Finalized after P0-V5. | PROPOSED, needs Founder |
| SC-040 | 06:105-106, 06:75 | Seven-year immutable records must coexist with the right to erasure. | Proposed: PII is encrypted with a per-principal key. Erasure destroys the key. Audit metadata and the hash chain stay, and the chain covers no PII. The legal basis for 7 years is checked in P0-V5. | PROPOSED, needs Founder |
| SC-041 | 06:92 | A plain SHA-256 of a phone number is reversible by brute force (only about 10 billion possibilities). | `data_principal_phone_hash` becomes a keyed HMAC. | Chief Architect |
| SC-042 | 04:11, 04:14 | "Works on 100% of SIMs" is unproven. | Treated as a hypothesis until the Doc 04 §3 SIM matrix passes. No product copy may claim it. | Chief Architect |

## C. Other findings from the cross-document audit

### Doc 01

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-050 | 01:82 | The SDK size limit (<45 KB gzipped) is unmeasured and may be unreachable with LiveKit's client library. | Hypothesis. Measured when the SDK is built in Sprint 4. | Chief Architect |
| SC-051 | 01:21-41 against 09:33-39 | The 7-step onboarding and the 4-step wizard differ in order and content. Doc 01 has sign-up and separates wallet from forwarding. | Doc 01's order governs. P01 steps map to it, with sign-up before the wizard. | Chief Architect |
| SC-052 | 01:62 | A 4-second dial must still pass the full compliance gate and consent checks. | The gate is never skipped to meet the 4 seconds. If it cannot finish in time the call is late. | Chief Architect |

### Doc 02

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-053 | 02:92 against 02:99-106, 13:80 | The heading says sub-150 ms, but the two-tier sequence runs to 280 ms. | The sequence governs: duck within 120 ms of voice energy, decide within 280 ms, flush immediately after. | Chief Architect |
| SC-054 | 02:19, 09:51 | "Warm in VRAM" and `WARM_PINNED` describe something a hosted API does not offer. | Wording replaced by what P0-V1 confirms about context caching. | Chief Architect |
| SC-055 | 02:59 | Speculative prefetch has no specification or budget. | Fact maps are already in worker memory at call start, so prefetch is limited to tool results that are safe to fetch early. Tenants opt in per tool, because tools can have side effects. | Chief Architect |
| SC-056 | 02:85 | Clause boundaries on `.` split "Dr. Ramesh", "10 a.m." and "₹1,500.50". | Boundary detection skips abbreviations and numbers. A number is never split from its unit or currency. | Chief Architect |
| SC-057 | 02:16, 02:68, 11:30 | Codec is PCMA or PCMU in one place, μ-law in others. | Negotiate with the trunk, preferring whatever it offers. Audio stages must support both. | Chief Architect |
| SC-058 | 02:21, 02:12 | Adding P50s and adding P95s stage by stage does not give the end-to-end P50 and P95. | Stage figures are budgets only. Pass or fail is the end-to-end measured distribution. | Chief Architect |

### Doc 03

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-060 | 03:12, 03:39, 03:78-79, 09:50 | Policy keys drift (`insurance_cashless`, `cashless_insurance`, `cashless_insurance_accepted`; `credit_udhaar_allowed`, `credit_or_udhaar_allowed`). | Canonical keys are those in the JSON schema at 03:74-80: `cashless_insurance_accepted` and `credit_or_udhaar_allowed`. | Chief Architect |
| SC-061 | 03:39 against 03:78, 03:137 | `UNSPECIFIED` and `UNSPECIFIED_ESCALATE` both appear. | `UNSPECIFIED_ESCALATE` only. | Chief Architect |
| SC-062 | 03:42, 03:106, 09:50 | `ZERO_DISCOUNT`, `NEVER_DISCOUNT` and `ALLOW_UP_TO_X_PCT` are mixed. | Enum is `ZERO_DISCOUNT` or `ALLOW_UP_TO_X_PCT`, with `max_discount_pct`. | Chief Architect |
| SC-063 | 03:89, 03:100, 09:49 | `RANGE_REQUIRES_INSPECTION` and `RANGE` are both used. | Enum is `FIXED` or `RANGE_REQUIRES_INSPECTION`. | Chief Architect |
| SC-064 | 03:88, 03:91, 03:125 | Add-on prices are a bare list, so nothing binds ₹300 to "X-ray". | Add-ons become objects with their own `addon_id`, `name` and `price_inr`. | Chief Architect (follows FR-03) |
| SC-065 | 03:56-64 | The schema has no address, though callers will ask where the business is. | `business_identity` gains a structured `address`. | Chief Architect |
| SC-066 | 03:68-71 | `mon_to_sat` and `sunday` are irregular keys, and `holiday_overrides` cannot say whether a holiday is closed or has special hours. | Schedule is keyed by weekday. Overrides are objects with a date and windows (empty means closed). | Chief Architect |
| SC-067 | 03:87 and catalog fields | Prices may be fractional for some businesses, but the verifier needs exact comparison. | Catalog prices are integer rupees at launch. A fractional price is a compile error shown to the owner. | Chief Architect |
| SC-068 | 03:107 | The refusal script exists in one language only. | Scripts are stored per launch language. | Chief Architect (follows FR-12) |

### Doc 04

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-070 | 04:54 against FR-18 | Doc 04 shows `GET diversion:e164:...`, but FR-18 makes it a hash. | FR-18 governs (`HGETALL` or `HMGET`). | Founder (FR-18) |
| SC-071 | 04:45, 04:64, 04:68 | The parser must handle `tel:` and `sip:` forms and national number formats, and History-Info needs correct index handling. | Parser normalizes to E.164 and picks the earliest diverting target by RFC 7044 index. Malformed headers fail to the next priority. | Chief Architect |
| SC-072 | 04:47-54 | Security gap: anyone who can reach our SIP edge could send a forged Diversion header and be answered as another business. | Diversion and History-Info are trusted only from allow-listed trunk IPs. BYOT tenants are limited to numbers they own. The Call Lab spoofer (09:58) works only in the simulator path. | Chief Architect |

### Doc 05

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-075 | 05:4, 01:35 | Whether ₹6.00/min includes 18% GST is undefined. It moves net revenue from ₹6.00 to about ₹5.08 per minute. | ₹6.00 is exclusive of 18% GST (FR-24). | Founder |
| SC-076 | 05:21-31 | COGS leaves out payment gateway fees, context-cache storage, GPUs and other fixed costs. | Rebuilt from official prices and measurements in the Phase 0 cost model. | Chief Architect |

### Doc 06

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-080 | 06:96 against 10:302 | `direction` is `VARCHAR(10)` with a CHECK in one, `VARCHAR(12)` without one in the other. | Enum `INBOUND`, `OUTBOUND`, `WEBRTC_SIM` with a CHECK. | Chief Architect |
| SC-081 | 06:103 against 09:110, 13:95 | Chain is HMAC-SHA256 in Doc 06, SHA-256 elsewhere. | HMAC-SHA256, because a bare hash can be recomputed by anyone who edits the records. | Chief Architect |
| SC-082 | 06:95 against 10:301 | `call_id` has no foreign key in Doc 06. | Foreign key to `call_sessions`. | Chief Architect |

### Doc 07

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-085 | 07:59 | The signature uses a timestamp, but no timestamp header is defined, so replay protection cannot work. | Add `X-Arohha-Timestamp` (Unix seconds). Receivers reject anything older than 5 minutes. | Chief Architect |
| SC-086 | 07:48 against 10:192-195 | `QUEUED_COMPLIANCE_VERIFIED` is not a valid call status. Rejected and blocked outcomes are also missing. | `call_status` gains `QUEUED_COMPLIANCE_VERIFIED`, `BLOCKED_BY_COMPLIANCE`, `REJECTED_INSUFFICIENT_FUNDS` and `NO_ANSWER`. | Chief Architect |
| SC-087 | 07:121-122, 07:130 against 10:313-326 | Field names differ, and `response_mapping` has no column. | Doc 07's names govern: `acoustic_filler_threshold_ms`, `parameters_schema`, and a new `response_mapping`. | Chief Architect |
| SC-088 | Doc 07 title and 01:77 | The document is titled OpenAPI 3.1 but has only 3 endpoints, with no OpenAPI file, error model, auth scopes, rate limits, pagination or `/v1/fact-graphs` definition. | The OpenAPI 3.1 contract in `packages/shared-schemas/` is the definition, including these. | Chief Architect |
| SC-089 | Doc 07 title, 01:83 | MCP is named but never specified. | Defined in the contract as MCP over Streamable HTTP, with the same timeout, filler and schema rules as HTTP tools. | Chief Architect |
| SC-090 | 07:39, 07:119 | Tenant-supplied URLs allow requests into our private network (SSRF). | HTTPS only, with private and metadata address ranges refused at registration and re-checked at connect time. | Chief Architect |
| SC-091 | 07:39, 07:119, 06:85 | Webhook and tool URLs are chosen by tenants and could carry transcripts out of India. | Needs a founder decision on whether these destinations must be in India. | PROPOSED, needs Founder |
| SC-092 | 07:51 against FR-17 | The 202 response shows `reserved_pulse_paise: 300`, but FR-17 reserves at call start. | The field states what will be reserved at call start. No money is held when a call is queued. | Chief Architect (follows FR-17) |

### Doc 08

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-095 | 08:17, 08:41, 09:100, 11:13 | The TTS fallback model differs by document. | One list, set after P0-V2. | Chief Architect |
| SC-096 | Doc 12 title against Doc 12 content | Doc 12 is titled a CI/CD spec but defines no pipeline. | CI is defined in Phase 0. It runs lint, type checks, tests and the mock gate. Deployment steps come with Sprint 4. | Chief Architect |

### Doc 09

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-100 | 09:72 against 02:14-21 | The 6-stage waterfall does not match the Doc 02 stages. | The waterfall shows the stages in SC-001, including header, first clause, verifier and egress. | Chief Architect |
| SC-101 | 09:122 | A whisper could inject unverified numbers into the call. | Whisper text cannot add facts. Anything spoken after a whisper still passes the verifier. | Chief Architect (follows FR-03) |

### Doc 10

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-105 | 10:120 | `source_call_id` has no foreign key. | Foreign key to `call_sessions`. | Chief Architect |
| SC-106 | Doc 10 title | The document promises a Redis keyspace and S3 layout but defines neither. | Redis follows FR-18. The S3 layout is defined in the architecture document. | Chief Architect |
| SC-107 | 10:37, 10:68-69 | A global `UNIQUE` on owner mobile, user phone and email stops one person running two businesses. | Kept for launch as the simplest correct behaviour. Recorded as a known limit in the architecture document. | Chief Architect |

### Doc 11

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-110 | 11:3 against 11:55 | Target MOS is ≥ 4.75 and the gate is ≥ 4.60. | 4.75 is the goal for `PRODUCTION_GA`, and 4.60 is the bar to leave `INTERNAL_LAB`. | Chief Architect |
| SC-111 | 11:17, 11:29-30 | Stage 4 is an audio filter, but it sits inside a "pre-TTS text" normalizer with a 1.8 ms budget. | Stage 4 runs on TTS output. The 1.8 ms budget covers stages 1 to 3 only. | Chief Architect |
| SC-112 | 11:45 | LoRA checkpoints are stored in the same bucket as call recordings. | Stored separately, so training jobs cannot reach recordings. | Chief Architect |
| SC-113 | 11:55 | The 500-utterance Golden Suite does not exist. | Created in Sprint 1 as a tracked task. | Chief Architect |

### Doc 12

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-115 | 12:9-40 against 13:31 | `tests/adversarial/` and `tests/integration/` are not in the tree. | Added at the repository root. | Chief Architect |
| SC-116 | 12:7, 12:10 | The tree is rooted at `arohha-core/`. | This repository root is `arohha-core/`. | Chief Architect |
| SC-117 | 12:50-51 | `NODE_ENV` is not a reliable production signal for Python services. | `APP_ENV` is the production signal. The gate refuses mocks when `APP_ENV=production`, whatever `ALLOW_MOCK_PROVIDERS` says. | Chief Architect |

### Doc 13

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-120 | 13:65 against 13:105 | The wallet race test is 20 calls in one place and 25 in another. | Both are run. | Chief Architect |
| SC-121 | 13:22 | Role 01 owns `docs/`, but the founder forbids editing them. | `docs/` is read-only. Corrections go in this file. | Founder |

## D. Rulings from the vendor reality check

Evidence is in `engineering/vendor-check/`. Each file cites the official source and the date it was checked.

### D1. Gemini on Vertex AI (P0-V1)

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-130 | 01:29, 02:19, 02:62, 03:122, 05:27, 08:16, 12:94-95 | `gemini-2.5-flash` and `gemini-2.5-pro` are past their published retirement date of 2026-10-20. | Neither is a design target. Models are pinned in ADR-002 after the benchmark. The India candidates are `gemini-3.5-flash` and `gemini-3.5-flash-lite`, because no other active model is available in `asia-south1`. `gemini-2.5-flash` may be used once as a measurement baseline if it still answers. | Chief Architect |
| SC-131 | 08:4, 08:16, 12:93 | `asia-south2` (Delhi) is not listed for any Gemini model, so the Tier-1 failover cannot exist. | Tier-1 is removed. An LLM failure goes to the India self-hosted fallback, or to the Doc 08 §2 human bypass. `GOOGLE_VERTEX_FALLBACK_LOCATION` is dropped for LLM use. | Chief Architect (follows FR-02) |
| SC-132 | 06:84, 08:4, FR-02 | Google documents an India ML-processing commitment only for Single Zone Provisioned Throughput and Batch. On-demand requests to `asia-south1` have no documented commitment, the model pages list on-demand only on global, `us` and `eu`, and the contract text says "Multi-Region". | Proposed: production use of Gemini stays blocked until Google confirms in writing that on-demand `asia-south1` requests are processed in India, or the founder approves Single Zone Provisioned Throughput (about $1,319 minimum for 1 unit for 1 week). Phase 0 tests send synthetic data only. | PROPOSED, needs Founder |
| SC-133 | Docs 02, 08, FR-02 | Several Google features move data out of region. | Inference uses only `asia-south1` hostnames, enforced by a build-time check. Never on the live path: the global or multi-region endpoints, Grounding, RAG Engine, Live API, request-response logging, thought summaries, `countTokens` with caller content, the Interactions API. | Chief Architect (follows FR-02) |
| SC-134 | 02:19, 09:51 | "Warm in VRAM" and `WARM_PINNED` are not real. Implicit caching is best-effort. Explicit caching is a stored object with a TTL and an hourly storage price. | Cache status values are `IMPLICIT_ONLY`, `EXPLICIT_ACTIVE`, `EXPLICIT_EXPIRED` and `CACHE_INELIGIBLE` (under 4,096 tokens). Every cache and implicit prefix is per tenant. Every Fact-Graph change creates a new cache and deletes the old one. Default strategy is set by the benchmark. | Chief Architect |
| SC-135 | 03:122, 02:62 | The header-then-speech format cannot be enforced by the API, and `responseSchema` cannot produce it. | Header-then-speech stays as a prompted plain-text format. The verifier treats a malformed header as a block. `responseSchema` is not used on the live path. `thinkingLevel: MINIMAL` is set explicitly. SDK automatic retries are off on the voice path. Streams are parsed through `finish_reason`. | Chief Architect |
| SC-136 | 05:27 | The LLM cost row uses a retired model and no turns-per-minute assumption. | Restated from measured usage in the cost model. The non-global rate for the pinned model applies. | Chief Architect |
| SC-137 | 08:3, 01:95 | Google's SLA for this API is 99.5%, and 429 errors do not count against it. The platform target is 99.95%. | The target stands as a platform goal. It depends on the human bypass absorbing LLM outages, and is unmeasured. Google's advice to retry on the global endpoint is forbidden by FR-02. | Chief Architect |
| SC-138 | 01:29, 01:47, 12:95 | No active Pro-class model is available in India, and Google warns of hallucination on handwriting. | Ingestion uses `gemini-3.5-flash` or `gemini-3.5-flash-lite`, set in ADR-002. Every field extracted from handwriting requires owner approval before compile. | Chief Architect |

### D2. Speech vendors and open-weight models (P0-V2)

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-140 | 08:15, 08:17, FR-02 | Sarvam's Trust Center says India-only, but its Terms of Service allow transfers abroad, and the Data Processing Addendum is available only on request. | Proposed: before any real caller data reaches Sarvam, the founder obtains a signed term stating India-only processing and storage including sub-processors, no training on inputs or outputs, and zero or ephemeral retention. Until then Sarvam receives synthetic data only. | PROPOSED, needs Founder |
| SC-141 | 12:87, 02:18 | The ASR URL points at the legacy translate socket. | `SARVAM_ASR_WS_URL=wss://api.sarvam.ai/speech-to-text-realtime/ws`, with `saaras:v3-realtime` and `saaras:v4` compared in the latency spike, 8 kHz input, and endpointing driven by our VAD. If Realtime is not enabled on the key, the GA socket is used for the benchmark only and the missing partials are recorded as a gap. | Chief Architect |
| SC-142 | 02:80, 02:81 | `auto-code-switch` does not exist, and vendor number normalization cannot be called "100% deterministic". | `language_code` is set per tenant locale, with `mode=codemix` where the evaluation favours it. Our deterministic number normalizer runs after ASR, and vendor digits are advisory. | Chief Architect |
| SC-143 | 02:20, 05:28, 11:8, 02:88, 11:24, 09:63 | The real model name is `bulbul:v4-flash`, and Sarvam says romanized Indic text degrades quality. | Model name as stated. The LLM writes Telugu and Hindi words in native script and English words in Latin script. Romanized examples in the documents show meaning only. The verifier, normalizer and lexicon must handle native script first. Tenant lexicons use native script, and IPA applies only to providers that accept it. | Chief Architect |
| SC-144 | 05:26, 05:28, 09:107 | Doc 05 assumes ₹0.0166/s for ASR and ₹0.50 per 1,000 TTS characters. Published pay-as-you-go is about ₹0.0082/s and ₹2.00 per 1,000 characters, with a ₹1.00 promotion that ends 2026-11-12. On Doc 05's own usage, COGS rises from ₹1.60 to ₹2.36 to ₹2.65 per minute. | Doc 05's rows are replaced (FR-24). ₹6.00/min stays (FR-01). FR-36 replaces the 65% margin flag. | Founder (FR-24, FR-36) |
| SC-145 | 09:114, 11:8, 11:12 | Sonic-2 stopped working after 2026-10-20. | Cartesia means `sonic-3.6`, pinned to the snapshot `sonic-3.6-2026-08-27`. FR-08 scope applies. Cartesia's default endpoint routes to the closest region and does not guarantee India. | Chief Architect (follows FR-08) |
| SC-146 | 08:15, 09:98, 12:100 | Chirp 2 is not offered in `asia-south1` and not available for Telugu or Hindi streaming. | Removed. Chirp 3 is not named as a fallback unless the Locations API shows it for `te-IN` and `hi-IN` in `asia-south1` and a measured test passes. | Chief Architect |
| SC-147 | 08:17 | Cloud Text-to-Speech has no `asia-south1` endpoint for its current models. | Removed from the fallback list. | Chief Architect |
| SC-148 | 08:15, 08:17, 08:41, 09:98, 09:100, 09:115, 11:13, 11:36, 12:99 | `Orpheus-Indic-3B`, `F5-TTS-Indic` and `Whisper-Large-v3-Turbo-Indic` do not exist. | TTS candidates are `kenpath/svara-tts-v1` and `ai4bharat/indic-parler-tts`. ASR candidates are `ai4bharat/indic-conformer-600m-multilingual` and `openai/whisper-large-v3-turbo`. None counts as a fallback until deployed and measured. `F5-TTS-Indic` is dropped from Track B. | Chief Architect |
| SC-149 | 11:45 | The LoRA target list only matches Parler-TTS, and on Llama-based models `out_proj` would be silently skipped. | `target_modules` are set per model family, and a training run fails if any listed module is not found. | Chief Architect (follows FR-05) |
| SC-150 | 08:16, 08:40, 09:99, 12:98 | `Qwen/Qwen2.5-32B-Instruct-AWQ` exists, but AWQ is on a deprecation path and Telugu and Hindi are unevaluated. | Repo ID as stated, vLLM upgrades pinned and tested. It does not count as a working fallback until evaluated in Telugu and Hindi. | Chief Architect |
| SC-151 | 08:15, 08:17, FR-02 | No working India-based ASR or TTS fallback exists today. | Until one is built and measured, a Sarvam failure sends the call to a human under Doc 08 §2. Candidates (Amazon Transcribe in `ap-south-1`, self-hosted models, and Azure Speech in `centralindia`, which would be a new vendor) are tracked in the sprint plan. | Chief Architect (follows FR-02) |
| SC-152 | 11:13, 11:36 | Open-weight model licences and lineage are unresolved, including the Llama lineage of `svara-tts-v1`. | Proposed: legal review before any commercial LoRA training. | PROPOSED, needs Founder |

### D3. LiveKit, Pipecat, Krisp and turn detection (P0-V3)

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-155 | 02:42, 04:47-54 | LiveKit exposes `Diversion` and `History-Info` to the application but does not route on them. Dispatch rules cannot use them. | Tenant resolution runs in the worker, before the call is answered. Trunks use `include_headers: SIP_ALL_HEADERS`. The worker reads `lk.sip.GetRemoteHeaders`, then the `sip.h.*` attributes, then applies Doc 04 §2.1 priority. A call with no resolvable tenant ends before answer or goes to the dedicated-DID path. Repeated header lines collapse to one value, so experiment E-01 must prove the original number survives. | Chief Architect |
| SC-156 | 01:80, 09:82 | LiveKit SIP does not offer mutual TLS. | Proposed: BYOT security is TLS with a server certificate, required SRTP, an IP allow-list per trunk and digest authentication where supported. Real mutual TLS would need a front SIP proxy, as a separate design with its own cost. Because this is a promise to enterprise customers, the founder decides. | PROPOSED, needs Founder |
| SC-157 | 02:16, 02:45 | G.711 is not passed through. LiveKit transcodes to Opus at 48 kHz, and the worker receives decoded PCM. | Doc 02's description is corrected. The cost of the transcode is measured in E-08. | Chief Architect |
| SC-158 | 08:28-30, 09:101, 13:92 | LiveKit SIP cannot answer with a 302. | The bypass is two mechanisms: carrier-side failover when our SIP edge is unreachable (subject to P0-V4), and worker-side `TransferSIPParticipant` or a SIP bridge to `fallback_human_e164` when the edge is up but the AI path is down. The Doc 08:30 loop guard stays. | Chief Architect |
| SC-159 | 02:21 | The "RTP Egress Jitter Buffer" row misdescribes the path. | Renamed "Room-to-SIP bridge path". Its numbers stay provisional until E-08 reports measured P50 and P95. Whether to enable the jitter buffer is decided by E-08. | Chief Architect |
| SC-160 | 02:106, 13:80 | `CLEAR_BUFFER` does not exist, and audio past `AudioSource` cannot be recalled (packets in flight, the SFU, the bridge mixer holding 60 to 100 ms, the carrier). | A true interruption raises `InterruptionFrame`, which clears the Pipecat output queue and calls `AudioSource.clear_queue()`. The under-15 ms figure applies only to the local signal and queue clear. The audio tail after a flush is measured and budgeted in E-03, and the queue is set to the smallest size that does not cause underruns. | Chief Architect |
| SC-161 | 02:108 | Neither LiveKit nor Pipecat exposes RTP timestamps or playout position, and Sarvam provides no word timing. | The transcript is truncated to an estimated playback position, which must err toward dropping words. Where the TTS gives no word timing, only clauses fully released are committed, and the interrupted clause counts as unspoken. Error is measured in E-04. | Chief Architect |
| SC-162 | 02:26, 12:3 | Pipecat has no dispatch integration, and its Vertex service defaults to `location="global"`. | `pipecat-ai==1.15.0` is pinned for Phase 0. Role 06 builds the room-attach step. The LLM adapter sets `location` to `asia-south1`, enforced by a test. | Chief Architect (follows FR-02) |
| SC-163 | 02:101 | `VolumeFrame` applies in order with queued audio, so a duck would land too late. | Ducking is a custom gain stage at the output mixer, driven by the barge-in state machine on VAD onset. Measured in E-05. | Chief Architect |
| SC-164 | 02:17, 12:69, 13:106 | Audio stays on our servers, but Krisp's terms require a continuous connection to Krisp's servers for licence and usage reporting. That conflicts with the zero-egress audit. | Proposed: before Krisp leaves the mock, confirm in the contract what is transmitted and where its servers are. The founder rules whether that traffic (no audio or transcripts) is an acceptable exception. If not, open alternatives are evaluated, or we run without Krisp. | PROPOSED, needs Founder |
| SC-165 | 02:17 | Smart Turn v2 is deprecated. The current v3.2 takes 16 kHz input, and Telugu is not among its 23 languages. Published figures sum to at least about 230 ms with Krisp, against Doc 02's 140 ms. | Row is provisional until E-06 reports measured numbers. For `te-IN`, turn detection must pass an accuracy check on synthetic 8 kHz Telugu before it is relied on. | Chief Architect |

### D4. Plivo and Indian telecom (P0-V4)

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-170 | FR-07, 04:34-45 | Plivo Zentrunk can terminate Indian inbound calls on our SIP endpoint, but only with an India data-region account (which cannot be changed later), an India-registered business, accepted KYC, and an endpoint physically in India. Calls that break this fail outright. | The founder confirmed on 2026-11-08 that the Plivo account is in the India data region and the company is registered in Hyderabad. KYC acceptance is still to be confirmed, and production endpoints must be physically in India. | Founder |
| SC-171 | FR-02, 06:84 | Audio is anchored in Plivo's Mumbai region, which fits FR-02. Stored data is another matter: Plivo's data-region definition does not cover storage, its sub-processor list shows customer data storage in the USA, and where Indian call logs are stored is undocumented. Plivo records nothing on Zentrunk. | Proposed: no call recording at Plivo, ever. The founder obtains written confirmation of where Indian call logs (phone numbers and timing) are stored, and decides whether that is acceptable. What happens if Mumbai fails is undocumented and is carried as a risk. | PROPOSED, needs Founder |
| SC-172 | 04:25, 09:81, 09:104 | Plivo's Indian numbers do not match the specs. 022 and 080 landlines are confirmed. 040, 011 and 044 are unconfirmed. 10-digit mobile VMNs are not offered in India. Toll-free is not listed. | Path C offers only what Plivo actually has in stock. 10-digit VMN is removed for Plivo. A read-only lookup on 2026-11-08 found 9,429 Indian local numbers, all 080 (6,427) or 022 (3,002), and none in 040, 011 or 044. So a public Hyderabad number is not available from Plivo today. Forwarding to an 080 number still works, because the caller never sees it. | Chief Architect |
| SC-173 | 04:34-74, 02:33, 09:68 | Plivo's documentation never mentions `Diversion` or `History-Info`. The shared-DID design may not work at all, and only real forwarded calls can tell. | A dedicated 1-to-1 DID per tenant, routed on the called number, is the default. It needs no carrier header. The shared-DID path and parser are still built, and are used only where the onboarding loopback proves the header arrives. Dedicated DIDs cost ₹200 per month each at list price, which goes in the cost model. | Chief Architect |
| SC-174 | 04:70 | The custom-header priority names an Exotel header, and no Plivo SIP header carries the original called number. `ForwardedFrom` exists only on the Voice API path and is carrier-dependent. | Priority 3 is kept in the parser for the Voice API path and BYOT, and is not relied on for Zentrunk. | Chief Architect (follows FR-07) |
| SC-175 | 08:25-30 | Plivo trunks have one SIP-only Fallback URI. No phone-number fallback or timeout control is documented, so the 1500 ms, 3-second probe and 302 behaviours in Doc 08 are not available as written. | The bypass when our SIP edge is down uses the Fallback URI to reach a small separate SIP responder in another zone, which bridges to `fallback_human_e164`. Timing is measured in Sprint 2. Doc 08's numbers are hypotheses. | Chief Architect |
| SC-176 | 08:14, 12:79-81 | A second carrier cannot take over an existing DID, because India numbers cannot be ported in. Airtel IQ and Tata offer only enquiry forms, and Tata's SIP trunking is labelled an alpha release. | The secondary trunk in Doc 08:14 is unconfirmed. Inbound has a single carrier dependency for now, carried as a risk. | Chief Architect |
| SC-177 | 04:16-17, 09:37-38, 09:80 | iPhones offer only unconditional forwarding in Settings. Busy and no-answer forwarding is left to the carrier. Apple also blocks links that try to turn on forwarding. | The iPhone guide says plainly that settings forward all calls. Conditional forwarding on iPhone uses the carrier app or a dedicated number. No deep link claims to enable forwarding. | Chief Architect (follows FR-04) |
| SC-178 | 04:21, 09:80 | MyJio has an official forwarding page. Airtel Thanks does not, and the "Call Manager" article is about something else. | The carrier-app path is confirmed for MyJio only. Airtel stays unconfirmed until the SIM matrix tests it. | Chief Architect |
| SC-179 | 05:25, 08:37 | Plivo lists ₹0.38 per minute in a 30-second pulse (₹0.19, against Doc 05's ₹0.20), ₹200 per month per number, GST extra. The default limit is 50 concurrent calls account-wide, with excess rejected rather than queued. More capacity needs Enterprise, from ₹1,00,000 per month. | Cost model uses these. Proposed: the founder decides on Enterprise when volume approaches 50 concurrent calls. | PROPOSED, needs Founder |
| SC-180 | 04:25, FR-07 | If Plivo treats Arohha as a reseller, each tenant may need its own KYC. This is a reading of Plivo's definitions and is unconfirmed. | Proposed: the founder asks Plivo in writing, because it changes the "live in 3 seconds" promise in Doc 04:26. | PROPOSED, needs Founder |
| SC-181 | 06:10, 06:40, 09:65, 09:77 | Plivo accepts 140-series provisioning only when the telemarketer entity is registered in Mumbai or Karnataka, and only through Tata. The company is registered in Hyderabad, so if Arohha is the telemarketer entity, Plivo cannot provide 140-series numbers today. | Promotional outbound stays off at launch (FR-25). The founder asks Plivo and the lawyer whether another registered telemarketer or a different provider can fill this role. | Founder (FR-25). The question to Plivo and the lawyer stays open |

### D5. AWS, GCP and fixed costs (P0-V6)

Prices are on-demand in Mumbai, 730 hours per month, at ₹94.1402 per USD (RBI, FBIL rate as at 1:00 pm on 6 November 2026). The sources and arithmetic are in `engineering/vendor-check/06-infra-cost.md`.

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-185 | 08:42, 10:12, 12:3 | ElastiCache does not offer Redis 7.2. It offers Redis OSS up to 7.1, or Valkey 7.2 and later, and Valkey is 20% cheaper on the same node. | Production target is ElastiCache for Valkey 7.2 or later in cluster mode, Multi-AZ. Local tests run on Redis 7.2 as Doc 12 states, and the billing suite also runs on Valkey before production. FR-18 key names are unchanged. | Chief Architect |
| SC-186 | 08:4 | `ap-south-2` (Hyderabad) has the needed services but is an opt-in region with separate quotas. | Kept as the disaster-recovery target. It does not count as live until enabled, zone-checked and quota-granted. | Chief Architect |
| SC-187 | 08:39 | `g6e.2xlarge` lists 48 GB, but AWS's table shows 44 GiB as the usable figure. | Plan on 44 GiB. | Chief Architect |
| SC-188 | 08:36-42 | The default GPU quota on a new AWS account is 0 vCPUs, and AWS publishes no approval time. | Filing the quota request is part of creating the AWS account, which needs founder approval. The lead time is unknown and is shown that way. | Chief Architect |
| SC-189 | 05:29, 08:36-42 | Doc 05's ₹1.60/min leaves out fixed costs. On Doc 08's sizing, the always-on platform is about ₹1,10,215 per month, the 2 GPUs are about ₹3,70,092 per month, and each voice node is about ₹24,534 per month. On Doc 05's own margin, break-even is 25,049 billed minutes per month without the GPUs and 109,161 with them. | Since no self-hosted fallback is working yet and FR-02 already sends those calls to a human, the 2 always-on GPUs are not bought for launch (FR-23). Figures are recomputed with measured costs in the founder package. | Founder (FR-23) |
| SC-190 | 08:37 | 45 concurrent calls per `c7i.2xlarge` has no vendor backing. LiveKit's guidance suggests 20 to 50 at most, and possibly 10 to 25. | 45 is a hypothesis. Capacity planning uses 20 to 25 until a load test reports P50 and P95 per concurrent call. | Chief Architect |

### D6. TRAI, DoT, DPDP, WhatsApp and payments (P0-V5)

This is an engineering reading of current official text, not legal advice. `engineering/vendor-check/05-regulatory.md` lists 15 questions for an Indian lawyer. Rulings that correct a document to stricter official text are applied now and reported to the founder. Anything that decides legal position is proposed.

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-200 | 01:49, 04:9-11, 04:28, 09:80 | DoT's 2024 USSD suspension named only `*401#`, and a DoT letter of 7 May 2026 superseded it from 1 July 2026, once carriers implement it. | FR-04 stands as a product decision. The documents' legal reasoning is out of date. The legacy drawer must not imply USSD is illegal, and it warns about the carrier's activation SMS. | Chief Architect (follows FR-04) |
| SC-201 | 06:11, 01:62, 01:65, 01:68, 07:17 | 1600 is only for Government and BFSI. 1601 is open only to Utilities and Logistics or Courier so far. Clinics, coaching institutes and D2C brands cannot get either, so Doc 01's three outbound playbooks do not work as written for launch customers. | Series choice depends on tenant eligibility. Launch is inbound first (FR-25). Outbound service calls for non-eligible tenants wait for a lawyer's opinion on regulation 3(1). | Founder (FR-25) |
| SC-202 | 06:10, 06:35-37, 09:77 | The default promotional window is 10:00 to 21:00 IST, not 9:00 to 21:00. Doc 06's 09:05 queue time would be a violation. | 10:00 to 21:00, queued for 10:05, with per-recipient preference bands. | Chief Architect (corrects to official text, reported to Founder) |
| SC-203 | 06:18-50, FR-11 | TCCCPR's Third Amendment (18 September 2026) covers "artificial voice technologies" as A2P calls, requires advance declaration to the operator, and treats undeclared calls as unsolicited. It starts around 17 November 2026. | The compliance gate refuses any outbound AI call without an `a2p_declaration_ref`. Who must declare (Arohha or the tenant) is a lawyer question. | Chief Architect (corrects to official text, reported to Founder) |
| SC-204 | 06:9 | The ₹2 to ₹10 lakh figures are penalties on telecom operators. Senders face suspension, a 15-day bar on all resources, then a year of disconnection and blacklisting, and on a shared trunk that hits every tenant. | Doc 06 corrected. Outbound numbers are allocated per tenant where possible, to limit the blast radius. Carried as a top risk. | Chief Architect (corrects to official text, reported to Founder) |
| SC-205 | 06:3, Doc 06 title, 06:75 | There is no "DPDP Act 2026". It is the Act of 2023 and the Rules of 2025. Consent Manager rules start 13 or 14 November 2026, and the main obligations 13 or 14 May 2027. The SPDI Rules 2011 apply until then. | Corrected. | Chief Architect |
| SC-206 | 06:12 | DPDP requires neither data localization nor AI disclosure. It does require notice, consent or a section 7(a) basis, erasure, 72-hour breach reporting, and parental consent for children. | FR-02 and the AI disclosure stay as founder and product rules, stated as such. Breach reporting and children's data are added to the compliance scope. | Chief Architect |
| SC-207 | 06:75, 06:105, Founder's brief | The only "seven years" in the Rules is for registered Consent Managers. For a company like ours the rule is a one-year minimum, then erasure unless another law requires more (Rule 8(3)). Doc 06's blanket 7 years is unsupported. | Proposed: retention is by purpose, with a one-year floor. PII is cryptographically erased at the end. Hash-chained audit metadata holding no personal data stays for 7 years. An erasure request is honoured subject to that floor. No default of 7 years in the schema. A lawyer confirms. This adjusts SC-040. | PROPOSED, needs Founder |
| SC-208 | 06:58, 06:61, 06:67 | The claim that customers cannot call back 160-series numbers is unverified, and the bridge is tied to series launch customers cannot use. | Claim removed from customer text until tested. The bridge triggers on eligible outbound service calls that went unanswered. | Chief Architect |
| SC-209 | 06:97-98, 07:17 | Series values need an option for declared ordinary numbers. `dl_template_id` is not required per voice call in any text read. | `TraiRoute` gains `A2P_DECLARED_NUMBER`. `a2p_declaration_ref` is added. `dl_template_id` is optional and not per call. | Chief Architect |
| SC-210 | 06:38 | DND scrubbing is an operator-side DLT function. | The gate stores consent and preference records and relies on operator scrubbing. | Chief Architect |
| SC-211 | 05:30 | India utility list price is ₹0.115, not ₹0.125, and utility messages inside the 24-hour window became chargeable on 1 October 2026. | Cost model updated. | Chief Architect |
| SC-212 | FR-09, FR-02 | Meta's Local Storage covers India at rest only. Message content may be processed elsewhere for up to 60 minutes, and the contact book is global. | Proposed: if WhatsApp ever goes live, the founder decides this exception first. The masked summary stays either way. | PROPOSED, needs Founder |
| SC-213 | 05:21-31 | Razorpay's 2% plus 18% GST is missing from COGS. UPI AutoPay pricing is on request. | Cost model updated at list price. | Chief Architect |
| SC-214 | 09:120-122 | Recording is processing under DPDP, and Telecom Act section 42 makes unlawful interception an offence without defining it for private monitoring. No rule covers supervisor whisper. `FLAG_FOR_FINETUNE` needs its own legal basis. | SC-039's safeguards stand as proposed, with recording and monitoring disclosure in the opening line. A lawyer confirms. | PROPOSED, needs Founder |

## E. Rulings from building the verifier (P0-S1)

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-220 | 03:42, SC-062 | The compiled maps had no bargaining policy. | `compiled-maps.v2.json` gains a required `bargaining_policy`. | Chief Architect |
| SC-221 | SC-038, 03:137 | "Free" had no defined policy key. | A "free" claim needs a true policy key whose name contains the word `free` (for example `parking_free`), or a price of zero on the cited item. Otherwise the clause is blocked. | Chief Architect (follows FR-03) |
| SC-222 | 03:137, 13:50 | The header could not state a discount percentage. | The header gains `discount_claims`. A spoken percentage must be declared, must not exceed `max_discount_pct`, and is allowed only under `ALLOW_UP_TO_X_PCT`. | Chief Architect (follows FR-03) |
| SC-223 | SC-032 | Facts in the compiled maps had no reserved names. | Reserved keys are `FACT.address`, `FACT.callback_sla_minutes` and `FACT.business_phone`. Add-on names go in `item_lexicon` under their `addon_id`. | Chief Architect |
| SC-224 | SC-029 | The meaning of an opening-hours claim was not defined. | `state: OPEN` for `today` means open right now, checked against the current IST time. For any other day it means open at some time that day. | Chief Architect |
| SC-225 | 02:85, SC-031, SC-056 | A range quote could be split into two clauses at "to", "se" or a dash, leaving a bound alone, which the verifier blocks. | The clause chunker never splits a number range. | Chief Architect |
| SC-226 | FR-14, P0-B1 | The local test system could not clear the 1 GB memory floor with Docker running. | A partial stack may start when free memory covers the sum of its containers' memory limits plus 100 MB, so it fits without swapping. The full stack keeps its 1 GB floor. There are no override switches. | Chief Architect (follows FR-14) |
| SC-227 | SC-222 | The rulings gave no way to declare a correct "no discount". | Declared as `policy_claims.max_discount_pct: false`. | Chief Architect |
| SC-228 | SC-222, 09:87 | Every spoken percentage must be a discount claim, so a GST rate cannot be spoken. | Blocked at launch. The AI may say taxes are extra, without a number. If tenants need a rate spoken, the contract gains a field. | Chief Architect (follows FR-03) |
| SC-229 | SC-222, 03:92 | A discount on an item marked `negotiable: false`. | Blocked. | Chief Architect (follows FR-03) |
| SC-230 | 03:129, 13:48 | On this computer `verify` meets the 0.5 ms target at P50 in every run, but P95 is 719 to 889 microseconds under sustained load, against 244 microseconds at full processor speed. | The target stands. The production verdict is measured on the production machine type in Sprint 1. | Chief Architect |

## F. Rulings from the compliance work (P0-B5)

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-231 | FR-13, 10:222 | The masked caller number accepted only `+91` numbers, so a withheld or foreign caller could not get a card. | `MaskedPhone` also accepts a masked foreign number and `WITHHELD`. `needs_you_escalations.caller_phone` is nullable. | Chief Architect |
| SC-232 | 10:71-74, 09:120-122 | `users_rbac.role` has no role for the people who use A07. | `SUPERADMIN_QA` is added. Whether A07 exists at launch stays a founder decision (SC-039). | Chief Architect |
| SC-233 | ADR-007 | ADR-007 is proposed, and depends on founder decisions and a lawyer's answers. | The schema carries the columns ADR-007 §11 lists, so either outcome can be built without another migration. Retention periods stay proposed (SC-207). | Chief Architect |

## G. Rulings from the database and billing work (P0-B2, P0-B3)

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-234 | 10:174, 10:288, SC-019 | Some money columns were in rupees or fractional paise, and a default voice model could not exist before any model reached GA. | `monthly_rental_cost_paise` replaces the rupee column. `total_cogs_subpaise` replaces `total_cogs_paise`. `active_voice_model_id` is NULL until a `PRODUCTION_GA` model exists. | Chief Architect (follows FR-01) |
| SC-235 | ADR-005 | Building ADR-005 needed three more scripts and some behaviour the record did not state. | Accepted: `heartbeat_lease`, `ack_settlement` and `true_up_wallet` scripts. The rebuilt flag holds a counter, so a true-up can detect anything that moved. A renewal on a lost lease marks the lease recovered, and that worker settles through the direct path. A call with no reserved pulses is flagged and not billed. | Chief Architect |
| SC-236 | 06:102 | No document lists the allowed consent purposes. | The migration holds a proposed closed list of 10 purposes. The founder and a lawyer confirm it, and a change needs a migration. | PROPOSED, needs Founder |
| SC-237 | SC-202, SC-210, SC-011 | Nothing stored per-recipient preferences and opt-outs, which the compliance gate needs. | `recipient_preferences` is added. The migration now has 32 tables. | Chief Architect |
| SC-238 | SC-015 | The schema owner role can still run `ALTER TABLE ... DISABLE TRIGGER`, which could switch off immutability. | In production, migrations run through a restricted pipeline, and the owner role is never used at runtime. Carried as a known risk until Sprint 4 sets this up. | Chief Architect |

## H. Rulings from the phone routing work (P0-S4)

| ID | Document and line | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-240 | 04:60-74, SC-173 | Doc 04 lists the dedicated DID last, but SC-173 makes it the default. | A dedicated DID that is mapped to a tenant wins over any header. On a shared DID the order stays `Diversion`, `History-Info`, then the custom header. | Chief Architect |
| SC-241 | SC-155 | LiveKit keeps one value per header name. For repeated lines, `SIP_ALL_HEADERS` and the RPC return the last line, and an explicit map returns the first. Without both, the original number can be lost. | Every trunk is created with `include_headers: SIP_ALL_HEADERS` and an explicit map of `Diversion` and `History-Info` to first-line attributes. The router merges both views. | Chief Architect |
| SC-242 | SC-072 | Through a published Docker port, LiveKit saw the Docker gateway as the source address, so the trunk allow-list would mean nothing. | Production networking must let LiveKit see the carrier's real source IP. Sprint 4 Terraform and the Red-Team egress audit both check this. | Chief Architect |
| SC-243 | 05:25, SC-179 | Plivo's API shows a rental of 2.5 and a voice rate of 0.00787 per number, with no currency stated. If that is US dollars, the voice rate is about ₹0.74 per minute, against the published ₹0.38. | Settled by the rate page in the founder's Plivo account, 2026-11-09: billing every 30 seconds, local numbers ₹0.376 per minute inbound, outbound starting at ₹0.20 per minute, and SIP phone, browser or app calls ₹0.248 per minute. Toll-free is not supported. The cost model uses these. Whether Zentrunk has a separate rate goes on the list of written questions for Plivo. | Founder |

## I. Rulings from the Red-Team review (P0-R1)

Findings are in `engineering/red-team/P0-part1-report.md`. The verifier still fails closed: when a rule cannot be applied with certainty, the clause is blocked.

| ID | Finding | Problem | Ruling | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| SC-244 | RT-05, Doc 13:104, SC-037 | A bare "Yes, it is" to "Is parking free?" passes, because only the spoken clause is searched. | The caller's last turn is checked for restricted terms, the way SC-034 checks it for items. If the caller named a term whose policy value is `false` or `UNSPECIFIED_ESCALATE`, a clause that does not cite that policy key is blocked and escalates. An affirmative answer on `false` is blocked. `UNSPECIFIED_ESCALATE` always escalates. | Chief Architect |
| SC-245 | RT-06, SC-037 | "No problem with parking" is read as a correct no. | Negating a problem word (`problem`, `issue`, `worry`, `dikkat`, `samasya` and their forms) does not negate the policy term. It counts as an affirmative claim. `paise nahi lagte` and its equivalents count as a claim that something is free. | Chief Architect |
| SC-246 | RT-07, SC-033, SC-221 | Word-sense exclusions swallow real "free" claims. | An exclusion applies only where the word is about a person's availability, with a second-person subject or a fixed time phrase (`are you free`, `aap free hain`, `free time`). Anywhere else `free` counts. | Chief Architect |
| SC-247 | RT-01, RT-02, RT-03, SC-034, SC-064 | A wrong price passes through a cited fact's digits, a distant item name, a decoy item, or an add-on. | A number attached to a named item must be that item's own price, whether or not a cited fact also holds those digits. Binding covers the whole clause, not 12 tokens. A clause naming several items with fewer prices is blocked unless the price is true for each item it could attach to. An add-on's price binds only to the add-on's id. | Chief Architect |
| SC-248 | RT-10, RT-11, SC-030 | Roman number words vanish, and unknown spellings compose into a different number. | In a clause that names an item or has a price cue, every number word in any script counts as a number. A numeric-looking word beside a number that cannot be parsed makes the whole expression unknown, which fails closed. It never composes into another value. | Chief Architect |
| SC-249 | RT-12 to RT-15, SC-029, SC-032, SC-224 | Hours are checked one time at a time, and weekday forms, holidays and ordinal dates escape. | Hours are verified as open-close spans and weekday sets against the map. A span that crosses a closed gap, a close time that is really an opening time, plural weekdays, weekday ranges, "every day" and "weekends" are all checked. "We are open" with no time cue means open now. Holiday words are checked against the map. Ordinal dates are dates. | Chief Architect |
| SC-250 | RT-16, RT-17, SC-032 | The "one minute" idiom hides real durations and callback times. Timing words with no digits are not checked. | The idiom mask applies only to hold-on phrases. A duration or callback cue overrides it. A callback promise with immediate timing and no digits is checked against `callback_sla_minutes`. | Chief Architect |
| SC-251 | RT-18, RT-22, SC-032 | Door numbers are read as dates, and address digits are checked one run at a time. | Hyphenated digit runs in a clause citing `FACT.address` are read as that address. Address digit runs are compared in order against the cited value. A locality word found in the cited address is not read as a number. | Chief Architect |
| SC-252 | RT-20, FR-16 | Ordinary words are blocked. | Near-miss matching does not fire on common words, using a reviewed stoplist that includes `until`. `emi` counts only in capitals or with a payment cue. "Opening" with no hours cue is not an hours statement. `వేలు` needs numeric context to be a thousand. `park` with a location cue is a landmark. The FR-16 line that names a restricted topic passes under `ESCALATE`. | Chief Architect |
| SC-253 | RT-04, SC-034 | Plural, fused and dotted item names are not recognised. | The verifier normalizes case, dots, spacing, zero-width joiners and English plurals when matching names. The compiler (S1-14) generates synonyms and spellings. | Chief Architect |
| SC-254 | RT-08, RT-09, SC-037, SC-038 | One policy key covers another subject, and a deferral word launders a claim. | A policy key covers only its own subject and never hides another key's value. A deferral counts only when no affirmative claim about the term remains in the clause. | Chief Architect |
| SC-255 | RT-19, GAP-6, Doc 03:143 | Direct restricted forms are missing, and everyday paraphrases escape. | The forms in RT-19 join the lists. So do the state scheme names (Arogyasri, Ayushman Bharat, CGHS), `paise nahi lagenge` and its equivalents, "come to your place" and its equivalents, and `bike stand`. Other paraphrases stay with QA, as Doc 03:143 says. New words go to the language review sheet. | Chief Architect |
| SC-256 | GAP-1, Doc 13:103 | A bare "It is ₹500" has no item to bind to. | The per-turn input gains `recent_item_ids`, the items named in the last 3 caller and agent turns, supplied by the turn loop. A bare price must belong to the item named in the clause or to a recent item. With neither, it is blocked. | Chief Architect |
| SC-257 | GAP-2, SC-003, SC-034 | A tool price beside an item name is blocked. | It stays blocked until the tool runner (S4-03) defines how a mapped tool field binds to an item. | Chief Architect |
| SC-258 | GAP-3, RT-23, SC-034 | True answers that also name another item are blocked. | `CALLER_ITEM_NOT_CITED` applies when the clause states a price for the caller's item without citing it, or states a bare price. A clause that explicitly names and cites a different item may pass. Each price must be cited for its own item. | Chief Architect |
| SC-259 | GAP-4, SC-032 | Invented localities pass. | A clause with a location-claim cue must cite `FACT.address`, and the place words after the cue must appear in the cited value. What the cues miss stays with QA. | Chief Architect |
| SC-260 | GAP-5, SC-032 | Vague durations pass. | `a couple of`, `a few`, `kuch`, `konni` and similar words before a duration unit count as durations and fail closed. | Chief Architect |
| SC-261 | RT-21, SC-031 | Any nearby `from` or `se` counts as the range qualifier. | The qualifier must be attached to the price: immediately before it, or in a fixed phrase such as `starts from`, `se shuru` or `nundi`. | Chief Architect |
| SC-262 | RT-24, ADR-009 | The static scan misses `from . import mocks`. | The scan also checks imported alias names. | Chief Architect |
| SC-263 | N-07, ADR-001 | "Any contract change fails CI" overstates the lock. | The lock catches drift. A contract change with a rewritten lock passes CI, and CI runs only when someone runs it. Until there is a remote with protected branches, contract changes are controlled by the rule that only the Chief Architect changes them. | Chief Architect |
| SC-264 | Part 2 scope, FR-27 | The first full stack start was listed for Red-Team Part 2. | It is in Wave 1's scope under FR-27, so Phase 0 sign-off does not wait for it. Part 2 covers the wallet race, billing, tenant isolation and erasure on the real stack. A further Red-Team pass re-runs Part 1 after the verifier fixes. | Chief Architect |
| SC-265 | ADR-007 §9, P0-B5-F1, FR-02 | Free text with no erased state stays after a caller's erasure: `call_sessions.call_objective`, `structured_output_schema`, `missed_call_whatsapp_bridge`, `needs_you_escalations.owner_response_text`, `recipient_preferences.consent_reference`. `idempotency_keys.response_body` stays until its row expires. | Fixed in Wave 1, before any real caller's data can flow. `owner_response_text` and `call_objective`, which can hold a person's details, join the erased state. The other three fields are defined as holding no personal data and are validated on write. `idempotency_keys.response_body` must not hold a caller's number. The outbox relay, when built, treats `pii_erased_at` as "do not send". | Chief Architect |
| SC-266 | RT2-01, ADR-005, SC-025, Doc 13:67 | A rebuild can overstate the balance when a worker's persistence lags by two renewals, and a prepaid wallet can overdraft. | The rebuild subtracts, per open call, the larger of the persisted `reserved_pulses` and the number of pulses the renewal schedule allows for the call's elapsed time, plus one. The guarantee then holds at any persistence lag, and the renewal path gains no dependency on PostgreSQL. No overdraft is accepted. In Wave 1 the worker writes the call row before its first reservation. | Chief Architect |
| SC-267 | RT2-02, FR-01, Doc 05:13 | A prepaid account can be rated at any even number of paise. | A schema constraint binds `PREPAID_WALLET` accounts to exactly 600 paise per minute. Custom rates stay for postpaid. | Chief Architect |
| SC-268 | RT2-03, ADR-007 §6 | `VERIFIED` is recorded with no checks. | `VERIFIED` is set only after the step 6 checks pass: decryption of a sample row fails, the tenant's chain verifies, and an audit row is written. A failed check leaves the request unverified and alarms. | Chief Architect |
| SC-269 | RT2-04, RT2-05, RT2-06, ADR-007 §6, §7, §10 | An older erasure reaches a call in progress, the principal's key id is outside the chain, and a restricted person can be read with one flag. | A call in progress is never reached by an older erasure. `data_principal_key_id` joins the chain fields. A restricted person is readable only through the compliance role, with a reason and an audit row. | Chief Architect |
| SC-270 | RT2-07 to RT2-10, SC-014 | Grants allow false data, and nothing checks the gateway's database login. | `arohha_platform` may move tool-call content only to its erased state, one way. `arohha_app` may not insert settlement money columns or a finished erasure request, through column-level insert grants. In production the gateway refuses a database login that is not `arohha_app`. | Chief Architect |
| SC-271 | SG-1, SC-265, ADR-007 §5 | Eight more columns can hold an erased person's data. | SC-265 is widened. `call_sessions.webhook_url`, `outbox_events.last_error`, `webhook_deliveries.error`, `audit_logs.target_id`, `audit_logs.reason`, `audit_logs.metadata`, `idempotency_keys.idempotency_key` and `dpdp_erasure_requests.rejection_reason` are defined as holding no personal data, with errors sanitized and keys validated on write, in Wave 1. `audit_logs` then holds none, so ADR-007 section 5's promise to delete such rows is withdrawn. FR-38 has since ruled that the erasure function wipes or redacts all 14 columns, and it takes precedence. | Chief Architect; Founder (FR-38) |
| SC-272 | SG-2, ADR-005, FR-17 | Reserved paise are stranded when a lease outlives its reconciler. | Once such a call is closed from PostgreSQL evidence, the true-up returns the reserved paise. Built in Wave 1 with the settler. The drift alarm stays. | Chief Architect |
| SC-273 | SG-3, FR-24 | `payments.amount_paise` does not say net or gross. | It is the net amount credited to the wallet. GST and the gross amount paid are recorded separately. Built with the top-up handler. | Chief Architect |
| SC-274 | SG-4, ADR-007 §10, S1-12 | A person with no ledger row leaves a plain number behind. | Every call writes its principal's ledger row even if the caller hangs up during the disclosure, marked as an incomplete playout, so erasure can always reach the number. In Wave 1. | Chief Architect |
| SC-275 | Replay, SC-253, SC-256, S1-14 | 12 true answers on real model output now block as `BARE_PRICE_NO_ITEM`, because the item's spelling is not in the S3 fixture's lexicon. | No fuzzy or phonetic matching in the verifier, because a near match could bind a real price to the wrong item. S1-14 generates spellings and short forms, and its acceptance includes replaying these 12 turns through the compiled lexicon. | Chief Architect |
| SC-276 | SC-244, SC-248, SC-249, SC-250, SC-259, SC-266 | Readings made while building the fixes. | Accepted. Ambiguous words (`do`, `das`, `saath`, `padi`, `bara`) count as numbers only in a price position. A claim on the first day of a weekday set stands for the set when the map gives all its days identical windows. An immediate-callback promise is allowed only when `callback_sla_minutes` is 5 or less. SC-244 applies per turn, so a turn whose caller named a false or unspecified term must cite that key even when the clause is on another topic. In location claims, Roman place words must be capitalised and a cue with no place is not a claim. Other idioms using bare unit words fail closed. SC-266's rebuild is `(max(persisted, scheduled) + 1) x pulse cost`, with `scheduled = 1 + floor((elapsed + 5) / 30)` on PostgreSQL's clock. | Chief Architect |
| SC-277 | Replay, Doc 03, SC-036 | 21 of the remaining blocks on real model output are right under the contract, but the speech itself was true. | Wave 1's prompt stops empty `fact_claims` arrays, stops the range qualifier on full ranges, and cites the first day instead of `today` for weekday ranges. The replay is repeated on the integrated pipeline. | Chief Architect |
| SC-278 | SC-268, RT2-03 | `arohha_platform` could still write `VERIFIED` directly, around `mark_verified`. | The database refuses a move to `VERIFIED` unless that request's `DPDP_ERASURE_VERIFIED` audit row already exists. | Chief Architect |
