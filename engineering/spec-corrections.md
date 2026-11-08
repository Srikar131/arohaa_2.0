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

### Scope notes on FR-08 (Cartesia)

Recorded by the Chief Architect so the exception stays as narrow as the founder wrote it:

1. Cartesia is never a failover path. FR-02 still governs failover, so a TTS failure goes to an India-based fallback or to a human.
2. Sarvam is the default voice for every tenant. Cartesia is used only when someone explicitly opts in.
3. Phase 0 benchmarks send synthetic text only.
4. Until the founder decides otherwise, opt-in voice comparison is limited to the Call Lab (P04) and Voice R&D (A06) with synthetic or owner-typed text. Live customer calls do not use Cartesia. Whether live calls may opt in is listed as a founder decision in the review package, because text on a live call can carry caller details out of India.

### Scope note on FR-09 and FR-13 (sprint boundaries)

Doc 08 §4 places the WhatsApp bridge in Sprint 2 and the 14-page UI in Sprint 3, and only Phase 0 is authorized. Phase 0 therefore delivers the WhatsApp mock adapter, its database tables and contract, and the one-line masked summary payload builder. The end-to-end loop and the dashboard UI are tasks in the Sprint 2 and Sprint 3 plan.
