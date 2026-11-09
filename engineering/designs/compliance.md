# Design: compliance

**Goal.** Keep calls, and the data they produce, inside the law and the founder's rules, in a way that can be checked: a masked owner summary, consent evidence and erasure, an outbound gate, and rules for staff who listen to live calls.

**Status.** Owner: Role 09. An engineering reading of official text, not legal advice.

| Part | State |
| :--- | :--- |
| Masked owner summary (FR-13) | Built and tested in Phase 0 (`apps/api-gateway/compliance/`). Runs on the mock (FR-09). |
| Consent evidence and erasure | Built and proven on real PostgreSQL 16 with the real roles (`compliance/consent_ledger.py`, `compliance/consent_store.py`, `tests/test_erasure_proof.py`). The design, `engineering/decisions/ADR-007-erasure-and-consent.md`, stays proposed until the founder and a lawyer decide. The key service and object storage in the proof are local mocks. |
| Tenant isolation test | Passing on real PostgreSQL 16 (`packages/database/tests/test_tenant_isolation.py`): catalog-driven, every tenant-owned table, including deliberate breaks that must be caught. |
| Outbound compliance gate | Design only, built in Sprint 3 (Doc 08 §4). |
| Transcript PII redaction (Doc 06 §4.2) | Design only, later sprint. No live call transcripts exist in Phase 0. |
| Live tap and whisper (A07) | **Proposal.** Nothing is built. It needs the founder and a lawyer (SC-039, SC-214). |

**Constraints.** FR-02 (India only), FR-09 (WhatsApp on a mock), FR-13 (one-line masked summary: no audio, transcript, caller name or full number), SC-212 (WhatsApp is not India-only even with Local Storage, the masked summary stays either way), SC-014 and SC-015 (RLS, immutability), SC-018 (no compliance default claims success), SC-039 and SC-214 (live tap), SC-041 and SC-081 (keyed token, HMAC chain), SC-201 to SC-210 (TRAI and DPDP corrections), SC-052 (the gate is never skipped).

## 1. Masked owner summary

**What it does.** `build_owner_summary` returns the one line for `NEEDS_YOU_OWNER` and `POST_CALL_SUMMARY` cards. `mask_caller_number` returns `+91 XXXXX XXX23` for an Indian number, `+1 XXXXXXXX23` for a foreign one (country code and last two digits, with the length hidden) and `WITHHELD` when the network hides the number (SC-231). Both meet the `MaskedSummaryLine` and `MaskedPhone` contract.

**The design.** A candidate line, usually written by the LLM, is sent only if it can be shown safe. Everything is checked on the canonical text that would actually be sent: NFKC, invisible characters removed, one line, only Latin, Devanagari and Telugu. Then, in this order:

1. Digit patterns on digits of any script: a run of five or more digits (phone, Aadhaar with its Verhoeff check, card with its Luhn check, account numbers), PAN, tokens mixing letters and digits.
2. Numbers written as words in English, Hindi and Telugu, native and Roman, counted together with digits so a mix cannot slip between the two checks. A digit budget of six per line.
3. Any identifier word (OTP, PIN, card, Aadhaar, phone) next to any number.
4. Names. Names are not looked for, because a list of names can never be complete. Every word must come from a closed vocabulary of ordinary words or from the tenant's own Fact-Graph terms, capitalised words are treated as possible names, and honorifics and first-person forms are refused.
5. Any known caller name or number passed in for this call is refused, even inside a tenant term.

A line that fails any check is replaced whole by a generic line chosen from the structured intent, in the owner's language, which contains no caller data. It is never edited and sent. The owner reaches the full text through `detail_url` in the India-hosted app.

Reason codes are returned for metrics. They never carry caller data.

**Rejected alternatives.**

| Alternative | Why rejected |
| :--- | :--- |
| Strip the bad spans and send the rest | The remainder can still hold what the filter missed, and reads badly. Replacement is simpler and safer. |
| A name list or a named-entity model | A list can never be complete in mixed-script Indian names. A model would be slow, probabilistic and another vendor. |
| Trust the LLM's prompt instructions alone | Not enforceable (FR-13). |
| Import the verifier's number tables | The gateway and the voice worker ship separately. The words are copied, and a test fails if the two drift. |

**Known limits.**

- A line can still hold up to six digits in total, with no run of five. A deliberate attempt to spread digits among listed words could fit a part of a number under that limit. Two short prices in one line need six digits, so the budget stays at six; the Chief Architect can lower it.
- A common English word that is also an uncommon surname, written in lower case at the start of a line, could pass as an ordinary word. Words that double as personal names were removed from the vocabulary, and a test holds a list of names checked against it.
- A tenant's own item or policy name is trusted as written, so an owner who types a name into a catalog item can have it appear.
- The acceptance rate for real LLM summaries is unknown until Sprint 2. Anything refused falls back to the generic line, so the failure is a less detailed card, not a leak.
- The Hindi and Telugu vocabulary and generic lines have not been reviewed by a native speaker. They should go on the founder's review sheet.

**Callers without an Indian number (SC-231).** `caller_masked` is required on owner cards. A withheld number becomes `WITHHELD`, and a foreign number keeps only its country code and last two digits, using the ITU's country-code lengths so no extra digit shows as a code. A stored value that is present but is not a valid international number raises `CallerNotMaskableError`, a data fault with no caller data in its message, rather than being reported as withheld.

## 2. Consent, retention and erasure

ADR-007 governs. Retention is by purpose with a one-year floor (Rule 8(3)). Personal data is cryptographically erased at the end. Audit metadata holding no personal data stays for 7 years as a founder rule (SC-207). An erasure request is honoured subject to the floor: data is locked at once and destroyed when the floor ends.

A caller's erasure is decided table by table in ADR-007 section 5. It wipes nine of the twelve tables with an erased state (the call, its escalations, leads, WhatsApp cards, outbox payloads, tool calls, the fine-tuning queue, the recipient's preferences, and the lead files that list the person) and excludes three (the business's own contacts, staff accounts and forwarding tests). The list is enforced by a catalog-driven test that fails if a table with an erased state has no decision. Open legal questions from that work, including whether an opt-out should survive erasure, are questions Q11 to Q15 in ADR-007.

The Red-Team's Part 2 fixes (brief P0-B5-F2, rulings SC-265, SC-268, SC-269 and SC-271) sit on top of that:

- `mark_verified` writes `VERIFIED` only after the ADR-007 section 6 step 6 checks pass: the key is gone and a sample row can no longer be decrypted, the tenant's whole chain verifies, and an `audit_logs` row records the outcome, all in one transaction. A failed check leaves the request unverified and says which check failed, in the exception, in a `DPDP_ERASURE_VERIFICATION_FAILED` audit row and in an error log (the alarm).
- A call in progress is never reached by an erasure older than the call. A returning caller's call is left alone, with its question, card and lead, even before its consent row exists. The person's own call in progress makes the destruction stop before anything changes (`ErasureCallInProgressError`) and run again when it has ended, so a request cannot close with data left on a live row. A call is in progress while it is `RINGING` or `IN_PROGRESS` and has no `ended_at`; a row stuck in those statuses is closed by the billing reconciler.
- `data_principal_key_id` joins the chain fields (payload version 2), so re-pointing a ledger row at another person is caught.
- A restricted person is readable only through `read_restricted_phone`: the compliance role (`arohha_platform`), a required reason that may not hold a phone number (SC-271), and an `audit_logs` row committed before the number is decrypted. The ordinary `read_phone` always refuses a restricted person.
- The 14 free-text columns the Red-Team's sweep found surviving erasure (SG-1) are recorded, with what the rulings say about each, in ADR-007 section 9, and section 5's promise to delete `audit_logs` rows holding personal data is withdrawn (SC-271). The column changes are Wave 1 work.

## 3. Outbound compliance gate (Sprint 3)

The gate runs before any `SIP INVITE` and fails closed. It is never skipped to meet a latency promise (SC-052). In order:

1. Tenant not suspended, kill switch off.
2. Classify the call. Mixed promotional content makes the whole call promotional (TCCCPR Second Amendment, Regulation 2(av) proviso; Doc 06 §2 step 3 is the in-call guardrail for this).
3. Series by tenant eligibility (SC-201, P0-V5 Q2): 140 for promotional, 1600 only for BFSI and Government, 1601 only for sectors TRAI has opened (today Utilities and Logistics/Courier). `A2P_DECLARED_NUMBER` only if a lawyer confirms it for a tenant's service calls. No eligible series means the call is blocked. Clinics, coaching institutes and D2C brands have no 1600 or 1601 today, so outbound for them waits on that opinion.
4. An `a2p_declaration_ref` for the CLI, or the call is refused (SC-203). An undeclared call is unsolicited under Third Amendment Regulation 4.
5. Promotional calling window 10:00 to 21:00 IST by default, queued for 10:05, with per-recipient preference bands (SC-202). DND scrubbing is the operator's function on DLT, so the gate stores consent and preference evidence and relies on the operator's scrub (SC-210).
6. Evidence for the claimed basis: inquiry within 7 days, application within 3 months, or registered explicit consent and its expiry (P0-V5 Q3).
7. The missed-call bridge runs on eligible unanswered service calls, not on a series (SC-208), on the mock (FR-09).

Rejected: a single trunk for all tenants, because one tenant's complaints can bar every tenant's numbers (SC-204). Numbers are allocated per tenant where possible.

## 4. Live tap and whisper (A07): PROPOSAL

Nothing here is built, and no live call may be tapped until the founder and a lawyer approve it. This restates SC-039 and SC-214 as concrete rules.

**The legal position, as far as official text goes (P0-V5 Q10, checked 2026-11-08).** There is no specific Indian rule on live monitoring of business calls or on a supervisor whispering to an AI. Three texts apply. DPDP Act s.2(x) makes recording "processing", so it needs a basis under section 4. Rule 6(1) of the DPDP Rules requires access control and logs. Telecommunications Act 2023 s.42(2)(b) makes it an offence to intercept "a message unlawfully", and does not define that for private monitoring, so a lawyer must say whether monitoring can fall under it in any scenario. RBI's 2008 recovery-agent circular requires recording for banks' recovery calls and its current status is unconfirmed. Sources: Telecom Act https://www.dot.gov.in/static/uploads/2025/07/f9cded65465151e5743f10ec386f3ad9.pdf ; DPDP Act and Rules as cited in ADR-007 ; RBI https://www.rbi.org.in/commonman/english/scripts/Notification.aspx?Id=347 .

**Preconditions. All must hold, or the session does not start.**

1. The tenant has opted in, in writing, with the approver and date on record, and the data processing agreement covers it (SC-039). Off by default. The tenant can revoke at any time.
2. The disclosure actually played on this call, from the playout event (SC-018), and its script includes the monitoring sentence. No played disclosure on record means no tap.
3. The caller has not objected, and the disclosure offered a human alternative (P0-V5 Q10 proposed ruling). An objection ends any session and blocks new ones for the call.
4. Not a class excluded pending legal advice: tenants serving minors (Q9 in ADR-007), and BFSI tenants until each regulator's rule is confirmed.
5. Operator inside India, enforced by network allow-list. Tap audio stays on the India path and is not stored by the session (FR-02).

**Staff access.** Named individuals on an allow-list, each approved by the Compliance Lead, with multi-factor sign-in per session. The list sits beside the `SUPERADMIN_COMPLIANCE` and `SUPERADMIN_QA` roles (SC-232): holding the role is not enough without being named on it. Access expires and is re-approved, proposed every 90 days.

**Each session.** A reason code from a closed list (for example QA sampling, an incident, a tenant's request) and a ticket reference, with no personal data in either. Listening is subscribe-only: the operator cannot speak on the call. Proposed limits: 10 minutes, renewable once with a new reason; one operator per call; a daily cap per operator. These numbers are proposals, not measured and not derived from law, and the founder sets them.

**Whisper.** Text only, a short length limit, no more than a small number per call. It goes through the same verifier as the LLM's own output and cannot add facts (SC-101), and everything spoken after it is still verified. It is logged after redaction.

**Audit.** An immutable row for every start, stop, whisper and flag: operator, tenant, call, reason, time, source country and outcome. No audio and no caller data. The Compliance Lead reviews samples on a schedule the founder sets. Tenants can see their own rows.

**`FLAG_FOR_FINETUNE`.** Off for real calls. Training on call audio is Arohha's own purpose, so Arohha is a Data Fiduciary for it and needs its own legal basis (P0-V5 Q8, Q10). Until a lawyer rules, only synthetic audio is used.

**Kill switch.** Global and per tenant.

**Disclosure draft (for legal and native-speaker review; not to be used on a live call).** The current Doc 06 line runs about 2.5 seconds. This one is longer, and its length must be measured.

- en-IN: "Hello, this is Meera, the AI assistant for Sri Sai Clinic. This call may be recorded, and our team may listen in to check quality. Say 'agent' any time to speak to a person."
- hi-IN: "नमस्ते, मैं श्री साई क्लिनिक की AI सहायक मीरा बोल रही हूँ। गुणवत्ता जाँच के लिए यह कॉल रिकॉर्ड की जा सकती है और हमारी टीम इसे सुन सकती है। किसी व्यक्ति से बात करने के लिए कभी भी 'एजेंट' कहें।"
- te-IN: "నమస్కారం, నేను శ్రీ సాయి క్లినిక్ AI అసిస్టెంట్ మీరా మాట్లాడుతున్నాను. నాణ్యత తనిఖీ కోసం ఈ కాల్ రికార్డ్ కావచ్చు, మా బృందం వినవచ్చు. ఎప్పుడైనా ఒక వ్యక్తితో మాట్లాడాలంటే 'ఏజెంట్' అని చెప్పండి."

**The founder decides.** Whether A07 exists at launch at all; the session limits; who is on the allow-list; the disclosure wording once the lawyer has seen it.

**A lawyer confirms (P0-V5 List 2, items 7 and 8).** Whether monitoring could be interception under section 42(2)(b) in any scenario; what disclosure wording is enough; whether whisper needs more; state and sectoral rules; recording rules per regulator for BFSI tenants.

## 5. Failure modes

| Failure | Behaviour |
| :--- | :--- |
| Candidate line unsafe or unparsable | Replaced by the generic line (never sent as is). |
| Non-text input, or very long input | Generic line. Long input is refused before any work is done on it. |
| Withheld or foreign caller number | `CallerNotMaskableError`, a code and no data. No WhatsApp card. |
| Compliance gate cannot decide | Call not dialled (fails closed). |
| Key service, erasure or chain failures | ADR-007 section 10. |

## 6. Test plan

Now: `apps/api-gateway/tests/test_masked_summary.py`: 152 hand-written adversarial inputs and 3,856 generated combinations (phone numbers in 14 renderings, across digit scripts and spoken forms, and 62 names in native, Roman and mixed scripts, each placed in several sentences), contract validation with the real JSON schema, full card shapes, parity with the verifier's number words, and tests of the vocabulary itself. Part 2, done: the catalog-driven cross-tenant test on every tenant-owned table (`packages/database/tests/test_tenant_isolation.py`, with deliberate-break runs that must be caught) and the erasure proof on the real database (`apps/api-gateway/tests/test_erasure_proof.py`), which shows per table that one person's rows are erased and everyone else's, including the same number in another tenant, are byte-identical. The Part 2 fixes (P0-B5-F2) add cases to the proof for each ruling: verification that passes, fails on a broken chain or a live key, and refuses without an audit row; a call in progress under every combination the rule distinguishes; and the compliance path by role, reason and audit row. Sprint 3: gate tests per corrected rule.

## 7. Rollback

The summary builder is a pure library behind the mock card path, so rollback is deploying the previous build. The other parts are designs and carry nothing to roll back.
