# ADR-007: Erasure, retention and consent evidence

**Status:** PROPOSED. It needs the founder and an Indian lawyer before it is final (SC-040, SC-207, SC-214). SC-041, SC-081, SC-015, SC-016 and SC-018 are accepted rulings it builds on.
**Owner:** Role 09. **Date:** 2026-11-08, revised 2026-11-09 (brief P0-B5-F1: the coverage decisions in section 5 and the proof on the real database) and 2026-11-10 (brief P0-B5-F2: the Red-Team Part 2 fixes, rulings SC-265, SC-268, SC-269 and SC-271).
**Working proof on the real database:** done for the mechanism, in `apps/api-gateway/tests/test_erasure_proof.py`, run on real PostgreSQL 16 with the real database roles. The key service and object storage in that proof are the local mocks (MOCK_PROVIDER_NOT_FOR_PROD). The legal questions in section 12 remain open: passing the proof does not settle them.

This is an engineering reading of official text, not legal advice. Every legal statement cites the official source. The sources were opened on 2026-11-08 for P0-V5; the quotes come from `engineering/vendor-check/05-regulatory.md`, and were not re-opened for this ADR (the link is slow today). Section 12 lists what a lawyer has to confirm.

## 1. Problem

Doc 06 asks for a 7-year immutable consent ledger and also for right-to-erasure workflows. Those two collide: SC-015 makes the ledger immutable, so its rows can never be edited or deleted, and the DPDP Act requires erasure. SC-207 also found that the 7-year period has no basis for a company like Arohha.

Two things have to be true at once:

- A record that proves notice and consent exists, cannot be altered unnoticed, and keeps verifying for as long as it is kept.
- When a person's data must go, it is really gone, and what is left cannot be tied back to them.

## 2. Decision

1. **Per-principal key.** Each pairing of tenant and phone number gets its own random 256-bit key, held only in wrapped form. Destroying it is what erases that person's phone number from the ledger.
2. **The ledger never holds plaintext personal data.** It holds the phone number encrypted under that key, and an opaque token computed from the number with that same key (SC-041). Everything else in a ledger row is non-personal metadata.
3. **The chain binds metadata and the token, never the number and never the ciphertext.** It is an HMAC-SHA256 chain (SC-081) over fields that erasure does not change, so it keeps verifying after erasure.
4. **Erasure means destroying the key and wiping mutable PII.** Ledger rows stay exactly as they are, with their signatures. After key destruction the token and the ciphertext cannot be turned back into a phone number by anyone, Arohha included.
5. **Retention is by purpose, with a one-year floor (SC-207).** Personal data is cryptographically erased when its purpose ends. There is no 7-year default anywhere in the schema. The audit metadata that holds no personal data is kept for 7 years as a founder rule (SC-207), not because DPDP requires it.
6. **An erasure request is honoured subject to that floor.** Inside the floor the data is locked down at once, and it is destroyed the moment the floor ends. A request never unlocks anything.

Sections 4 to 7 are the design. Sections 11 and 12 are what must change and what must be confirmed.

## 3. What the official text says

| Point | Official text | What this design does with it |
| :--- | :--- | :--- |
| Erasure duty | DPDP Act s.8(7): erase on withdrawal, or when "it is reasonable to assume that the specified purpose is no longer being served", unless retention "is necessary for compliance with any law". s.12(3): "shall erase her personal data unless retention of the same is necessary for the specified purpose or for compliance with any law". | Erasure workflow, section 6. Applies from 13/14 May 2027 (below). |
| One-year floor | DPDP Rules, Rule 8(3): retain "such personal data, associated traffic data and other logs of the processing for a minimum period of one year from the date of such processing ... after which the Data Fiduciary shall cause such personal data and logs to be erased, unless further retention is required for compliance with any other law". Rule 8(3) illustration, Case 1: records kept "even if X deletes her account". | The floor in section 6. A request inside the floor does not shorten it. |
| Burden of proof | DPDP Act s.6(10): "the Data Fiduciary shall be obliged to prove that a notice was given by her to the Data Principal and consent was given". | Why consent evidence exists at all. It states no period. |
| Seven years | DPDP Rules, First Schedule, Part B, item 4(c), binds a registered Consent Manager only ("shall maintain such record for at least seven years"). No such duty on a Data Fiduciary or Processor. | SC-207. The 7 years here is a founder rule on non-personal metadata and is labelled so. |
| Personal data | DPDP Act s.2(t): data about an individual "identifiable by or in relation to such data". | A keyed token is treated as personal data until its key is destroyed. |
| Encryption and logs | DPDP Rules, Rule 6(1)(a) lists "encryption, obfuscation, masking or the use of virtual tokens" as safeguards. Rule 6(1)(e): logs retained a year. | Encryption with per-principal keys; access logs. |
| Commencement | G.S.R. 846(E), Rule 1: Rules 3, 5 to 16, 22 and 23 apply eighteen months after publication (13/14 May 2027, per P0-V5). Until then the SPDI Rules 2011 apply (section 43A of the IT Act stays until then). | Built to the DPDP standard now, as P0-V5 proposed. |
| Cryptographic erasure | NIST SP 800-88 Rev. 2 defines it as "making recovery of the decrypted target data infeasible". It is a US standard, not binding in India. Neither the Act nor the Rules defines "erase". | Recognised as a technique, not as a legal answer. Question Q1. |

Official URLs (all checked 2026-11-08 for P0-V5): Act https://www.meity.gov.in/static/uploads/2024/06/2bf1f0e9f04e6fb4f8fef35e82c42aa5.pdf ; Rules G.S.R. 846(E) https://www.meity.gov.in/static/uploads/2025/11/53450e6e5dc0bfa85ebd78686cadad39.pdf ; commencement G.S.R. 843(E) https://www.meity.gov.in/static/uploads/2025/11/c56ceae6c383460ca69577428d36828b.pdf ; corrigendum G.S.R. 892(E) https://www.meity.gov.in/static/uploads/2025/12/3c7ebbae0e5456f493f486e6845df86b.pdf ; NIST glossary https://csrc.nist.gov/glossary/term/cryptographic_erase and SP 800-88r2 FAQ https://csrc.nist.gov/files/pubs/sp/800/88/r2/final/docs/sp800-88r2-faq.pdf (read by excerpt).

## 4. Keys

| Key | Held where | What it protects | Destroyed when |
| :--- | :--- | :--- | :--- |
| `K_wrap` | Key service (AWS KMS in `ap-south-1` in production, the tagged mock locally, FR-10). | Wraps every per-principal key. Each wrap binds `tenant_id` and `data_principal_key_id` as encryption context, so a wrapped key cannot be moved to another principal. | Rotated. See section 9 on backups. |
| `K_P`, per principal | `data_principal_keys.wrapped_key`, wrapped by `K_wrap`. Never stored plain. | Two working keys are derived from it with HKDF-SHA256 and fixed labels: `K_P_enc` (AES-256-GCM of the phone number) and `K_P_mac` (HMAC of the phone number). | Erasure or end of retention. |
| `K_lookup`, per tenant | Derived with HKDF from a key-service master, with `tenant_id` as the label. | `data_principal_keys.phone_lookup_hash`, used to find the principal for a phone number. | Never by erasure; the hash it produced is deleted. |
| `K_chain`, per tenant | Derived with HKDF from a key-service master, with `tenant_id` as the label. Version stored with each row. | The hash chain (SC-081). | Never by erasure. Only for chain rotation. |

Two keyed values exist on purpose, because they do different jobs:

- `phone_lookup_hash = HMAC(K_lookup, E164)` lives in a mutable row. It answers "do we already know this number?" and it is deleted on erasure.
- `data_principal_phone_hash = HMAC(K_P_mac, E164)` lives in the immutable ledger as a CHAR(64) (SC-041). It is the principal's opaque token. Because `K_P_mac` is destroyed with the key, it cannot be recomputed by anyone after erasure, even by someone holding the phone number and every other key in the system. A plain or global-key HMAC of the number could be recomputed by anyone holding the key and a phone number (P0-V5 raised this), so that alternative is rejected in section 13.

`data_principal_phone_encrypted` is AES-256-GCM under `K_P_enc`, with a random 96-bit nonce and `consent_id` and `tenant_id` as associated data. It is stored as nonce, ciphertext and tag together. It is never part of the chain.

A principal is a pairing of tenant and phone number, not a phone number. Tenant A's caller and tenant B's caller are separate keys, and erasure at one tenant does not touch the other (RLS, SC-014).

Why one key per principal rather than one per record: the only personal datum in the ledger is the phone number, identical on all that person's rows, so a longer-lived newer row does not over-retain a different value. Call content has its own expiry, outside the ledger (section 5).

## 5. Retention by purpose (SC-207)

The application sets `retention_expires_at` when a row is written, by purpose. No retention default exists in the schema. The periods below are proposals for the founder and a lawyer to set. Any period longer than the floor needs a named legal basis and the lawyer's sign-off.

| Data | Where | Purpose | Floor | Proposed period | At the end |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Phone ciphertext and token (consent evidence) | Ledger, under `K_P` | Prove notice and consent (s.6(10)) | One year (Rule 8(3)) | One year after the principal's last consent event, unless a named law requires more | Destroy `K_P` |
| Recording | S3 Mumbai | Service to the caller; dispute handling | One year if content falls under Rule 8(3) (Q3) | Set per tenant, default one year | Delete object |
| Caller number, redacted transcript, structured extraction | `call_sessions` | Service to the caller | Same | Same as the call | Overwrite to erased state |
| Caller phone and question text | `needs_you_escalations` | Answering the caller | Same | Same as the call | Overwrite to erased state |
| Phone in `campaign_leads` and `whatsapp_messages` | PostgreSQL | Outreach and messaging | Same, plus TCCCPR consent expiry | Same as the campaign | Overwrite to erased state |
| Processing and access logs | `audit_logs` | Rule 6(1)(e), Rule 8(3) | One year | One year | Not deleted row by row. Under SC-271 these rows hold no personal data (section 9, item 8), so the earlier promise to delete rows holding personal data is withdrawn. Q14 asks a lawyer whether Rule 8(3) still requires the logs themselves to go. |
| Consent audit metadata (no personal data) | Ledger rows | Tamper-evident record of what was disclosed and consented | None | 7 years (founder rule, SC-207) | Removed by partition under a break-glass procedure, first possible in 2033 |
| Money records | `ledger_journal_entries`, `gst_invoices` | Statutory accounts | Other law (Companies Act s.128(5), 8 financial years; Income-tax FAQ; CGST s.36 not verified, see P0-V5 Q9) | Statutory | Not erasable, and must not hold caller data |

Two hard rules follow:

- Metadata carries no free text. `consent_purpose` is a closed set, so the metadata cannot acquire personal data by accident.
- `ledger_journal_entries.metadata` and the money tables never hold a caller's number or name. Billing refers to `call_id`.

### What a caller's erasure reaches, table by table

The migration gives twelve tables an erased state (a `pii_erased_at` column). Each is decided here, one row per table. WIPED means a caller's erasure erases the personal data for that person. EXCLUDED means it does not, and the Reason column says why and what removes that data instead.

The code holds the same list in `apps/api-gateway/compliance/consent_store.py` (`ERASURE_WIPED_TABLES` and `ERASURE_EXCLUDED_TABLES`). A test reads the catalog, this table and the code, and it fails if a table with an erased state has no decision, if a table is listed as both, or if this table and the code disagree.

| Table | Decision | Reached through | Reason |
| :--- | :--- | :--- | :--- |
| `call_sessions` | WIPED | Calls the ledger links to this principal, and calls with this number that no other principal's ledger row claims (a missed call has no consent row). A call still in progress is never reached (section 10, SC-269). | Holds the caller's number, transcript, extraction, session facts and the recording's location. A later call under a new key belongs to that new principal and stays (section 10). |
| `needs_you_escalations` | WIPED | The principal's calls, and any escalation holding this number that no other principal's call owns (a withheld caller can give their number on the line). A question on a call still in progress is not reached (SC-269). | Holds the caller's number and the question they asked. |
| `campaign_leads` | WIPED | Every lead of this tenant with this number, dialled or not, and any lead linked to the principal's calls. A lead on a call still in progress is not reached (SC-269). | A lead row is the person's number and name. A lead never dialled has no call link, so the number is the only way to find it, and step 2 of section 6 excludes this person from campaigns anyway. |
| `whatsapp_messages` | WIPED | The principal's calls and escalations, and cards sent directly to this number (`CUSTOMER_CONFIRMATION`, `MISSED_SERVICE_CALL`). Owner-facing cards are reached only through the person's own calls. A card about a call still in progress is not reached (SC-269). | Holds the payload and the peer's number. An owner whose number is also a caller keeps the cards about other people's calls. |
| `outbox_events` | WIPED | Events whose payload names one of the principal's calls, in the webhook shape (`data.call_id`) or the card shape (`call_id`). | Webhook payloads carry numbers and transcripts. A wiped event that was still pending must not be delivered: the relay treats `pii_erased_at` as "do not send". |
| `mcp_tool_invocations` | WIPED | The principal's calls. | `request_redacted` and `response_mapped` can still identify the caller after redaction, through a booking, order or account reference (Doc 07, SC-013). |
| `prosody_finetune_dataset` | WIPED | The principal's calls, and the audio slice object in S3. | Text and an audio slice cut from the caller's call (Doc 09 A07). `FLAG_FOR_FINETUNE` is off for real calls until a lawyer rules (SC-039), and this path exists for the day it is on. What a trained checkpoint keeps is question Q12. |
| `recipient_preferences` | WIPED | The keyed hash of this number. The row stays if another live principal still holds the same number. | The hash is personal data while `K_lookup` exists (section 4). Whether an opt-out should outlive erasure as a suppression record is question Q11, which this table does not settle: until a lawyer answers, the hash is removed as the schema's erased state requires. |
| `uploads` | WIPED | Only `CAMPAIGN_CSV` lead files of campaigns that list this person, found through their lead rows. The file object and the row's pointers go. | A lead file names many people, so the whole file is deleted: rewriting a shared CSV in place would be more complicated and more fragile. Everyone it lists keeps their row in `campaign_leads`, so nothing about them is lost. Other kinds of upload (brochures, catalogs, voice notes, URLs) are the tenant's own content and stay. |
| `tenants` | EXCLUDED | Not reached. | The business's own owner and fallback numbers, not a caller's. Cleared by tenant offboarding (SC-020), which is not built yet. |
| `users_rbac` | EXCLUDED | Not reached. | Tenant staff and Arohha staff accounts, not callers. Cleared by a staff member's own account erasure, which is not built yet. |
| `loopback_verifications` | EXCLUDED | Not reached. | Only the tenant's own numbers in forwarding set-up tests (Doc 04). No caller is ever in it. |

Several of these tables hold the number in the clear and can only be found by it, so the worker reads the number once, with this principal's key, from one ledger row just before destruction (section 6, step 4). `recipient_preferences` needs no number: it is found by the lookup hash stored on the key row itself.

Free text that has no erased state is listed in section 9 (item 8), with what the rulings SC-265 and SC-271 say about each column. The column changes themselves are Wave 1 work.

## 6. Erasure workflow

States of a `dpdp_erasure_requests` row: `RECEIVED`, `RESTRICTED`, `SCHEDULED`, `DESTROYED`, `VERIFIED`, or `REJECTED` (not the person, or a named legal hold).

1. **Receive.** The tenant, as Data Fiduciary, confirms the person's identity and raises the request; Arohha is its Data Processor (P0-V5 Q8). The request row stores a reference to the principal, never the number.
2. **Restrict, immediately.** No product use from this moment: excluded from campaigns and callbacks. Decryption only through the compliance role, with a reason, audited. A lookup of this number reports "restricted". In code (SC-269, RT2-06) that is `read_restricted_phone`: it runs only as `arohha_platform`, the role the erasure worker already uses (no separate compliance login exists; one would be a migration change), a written reason is required and may not hold a phone number (SC-271), and the `audit_logs` row is committed before the number is decrypted, so a read without a record cannot happen. The staff member reading is recorded as `actor_user_id`, and the Wave 1 API must offer this path only to the `SUPERADMIN_COMPLIANCE` role (Doc 10, SC-232). The ordinary `read_phone` refuses a restricted person whichever role asks and whatever flag it passes: its old `allow_restricted` flag now returns no number and writes a refusal row. Which reasons are legitimate during the restriction is question Q15.
3. **Schedule.** `destroy_at = max(now, latest processing timestamp + floor)`. The floor is the Rule 8(3) one year. A named law can extend it, and then the citation is recorded on the request. Inside the floor the person gets a dated answer, not silence (wording is a lawyer's call).
4. **Delete the stored objects first,** outside the transaction: recordings, audio slices, and the campaign lead files that list the person (section 5). Deleting an object twice is harmless, so a crash before the commit simply runs this step again. The reverse order could lose an object's location in a crash and leave a recording nobody can find. Before deleting, the worker reads the person's phone number once from a ledger row, using this principal's key, because several tables hold the number in the clear (section 5). This read belongs to the erasure workflow, not to product use. If the key service or the read fails, destruction stops here and the request stays scheduled: a key is never destroyed while its rows cannot be found.
5. **Destroy, at `destroy_at`,** in one database transaction: erase the rows of every table marked WIPED in section 5 for this principal (each statement writes only the erased state and only for this tenant), and in `data_principal_keys` set `wrapped_key` and `phone_lookup_hash` to NULL and record `destroyed_at`. The row stays as a tombstone with no way back to a number. If an object appeared after step 4 (a recording found by the transaction that was not deleted), the transaction rolls back and the step is retried, so an object's location is never erased while the object still exists. A call in progress is never reached by this erasure: the person's own call holds the whole step back until it ends, and a returning caller's call is left alone (section 10, SC-269).
6. **Verify.** `mark_verified` runs the checks and only then sets `VERIFIED` (SC-268, RT2-03), all in the transaction that changes the status. The principal's key is gone and decryption of a sample row of this principal fails (a principal with no ledger row has no ciphertext to try, so only the key check applies, and the audit row records `sample_consent_id: null`); a wrapped key that is still present is tried for real, so the record can say whether the number is still readable. The chain over the tenant's rows still verifies. An `audit_logs` row records the outcome, holding references and counts only, and it is written before the status changes, so `VERIFIED` cannot exist without it. The database enforces this as well: a move to `VERIFIED` is refused unless the request is `DESTROYED` and its `DPDP_ERASURE_VERIFIED` audit row exists, and a `VERIFIED` request stays so (SC-278). A failed check leaves the request `DESTROYED`, writes a `DPDP_ERASURE_VERIFICATION_FAILED` audit row, logs an error (the alarm) and raises `ErasureVerificationError` saying which check failed; a repair and a retry can still verify it. No ledger row is added or changed: the ledger records consent, and erasure is not a correction of a consent record.

A person who rings again after erasing gets a new principal with a new key and token. Nothing connects the two.

Withdrawal of consent starts the same flow at step 2 (s.6(4) and s.8(7)).

## 7. The ledger row and the hash chain

Fields come from Doc 06 and Doc 10 as corrected. Added by this design: `chain_seq`, `prev_signature`, `data_principal_key_id`, `chain_key_version`.

- `ai_disclosure_played` and `disclosure_timestamp_ms` have no defaults and come from the actual playout event (SC-018). The consent row is written after playout, never before.
- `consent_artifact_signature = HMAC-SHA256(K_chain, prev_signature || canonical(payload))`, with `prev_signature` set to 64 zeros for the first row of a tenant's chain.
- `payload` is canonical JSON (sorted keys, no spaces, UTC timestamps at microsecond precision, explicit nulls) with a version field (now 2), covering `tenant_id`, `consent_id`, `chain_seq`, `chain_key_version`, `call_id`, `direction`, `trai_series_used`, `dl_template_id`, `a2p_declaration_ref`, `ai_disclosure_played`, `disclosure_timestamp_ms`, `consent_purpose`, `retention_expires_at`, `created_at`, `data_principal_phone_hash` (the token) and `data_principal_key_id` (SC-269, RT2-05). `consent_ledger.CHAIN_FIELDS` is this list. Version 2 was introduced by this change; nothing is in production, so no version 1 chain exists anywhere that would need migrating.

**Why the token is in the chain.** The ledger exists to prove that a particular person received a particular notice (s.6(10)). Without the token in the chain, someone with write access could move a row to a different person and the chain would not notice. The token is opaque, and after key destruction it can no longer be linked to anyone, so no personal data survives inside the chain. `data_principal_key_id` is in the chain for the same reason: reads and erasure reach a person through it, so re-pointing a row at another principal must also be caught (SC-269, RT2-05). The key id is itself an opaque reference, and the principal's row keeps it after destruction, so the chain still verifies. Q2 asks a lawyer to confirm this reading. The alternative, excluding the token, is recorded in section 13.

**Why the chain survives erasure.** Erasure changes only `data_principal_keys` and other mutable tables. No ledger field covered by the chain changes, and `K_chain` is never destroyed. Verification only re-reads stored values, so it gives the same answer before and after erasure.

**One chain per tenant, written one at a time.** A writer takes a transaction-level advisory lock on the tenant's chain, reads the head, and inserts the next row. `UNIQUE (tenant_id, chain_seq)` makes a fork impossible even if the lock is skipped by mistake. Consent rows are written once per call, so per-tenant serialisation is the simplest correct design; the cost is measured in Sprint 3.

**What verification catches.** Edited rows, reordered rows and rows removed from the middle. What it cannot catch alone: deletion of the newest rows, and forgery by someone who holds `K_chain` (the key has to exist to verify). So the chain head is copied to `audit_logs` daily, and in production to a write-once store in Mumbai (proposal, a founder cost decision).

## 8. What is destroyed, what stays

| Item | After erasure |
| :--- | :--- |
| `data_principal_keys.wrapped_key` and `phone_lookup_hash` | Set to NULL. Key material gone from the live database. |
| Mutable PII (section 5) | Overwritten to the erased state, in every table section 5 marks WIPED. |
| Stored objects | Recordings, audio slices and the campaign lead files that list the person: deleted. |
| Ledger row fields (chain, metadata, token, ciphertext, signature) | Unchanged. |
| `dpdp_erasure_requests` and the tombstone | Kept as audit of the erasure. They hold no personal data. |
| Chain verification | Still passes. |

## 9. What remains identifiable after erasure

Stated plainly, because a lawyer has to judge it (Q2, Q7):

1. **The token and the ciphertext.** Unusable: the key is gone, so neither can be tied to a number. The token does still link that person's own rows together.
2. **Call metadata.** `call_id` and the `call_sessions` row keep tenant, time, duration and the dialled number, with the caller's number and content wiped. Someone who independently knows who called that number at that time could still connect the dots.
3. **Backups.** Copies of the wrapped key and of mutable PII remain in database backups until those backups expire. So erasure is complete in the live system at once and everywhere only when the last backup holding it expires. The restore runbook must replay the erasure log, and that log must live outside the database's backup chain, otherwise a restored backup would bring erased people back. The backup retention period is not set yet; it decides how long "everywhere" takes. A cleaner option is to re-wrap active keys under a new `K_wrap` at each backup-retention interval and retire the old one (proposal).
4. **Carrier and platform records.** Plivo's call logs hold the number and timing outside our control (SC-171). WhatsApp when live (SC-212) receives only the masked summary.
5. **The tenant's own systems.** A tenant's CRM or staff notes are the tenant's to erase.
6. **Key-service audit logs** hold key and principal identifiers only.
7. **Sole proprietors.** A tenant that is an individual has a `tenant_id`, which links to their own business identity. Their own data is handled under their account, not a caller's erasure request.
8. **Free text outside the erased state.** Fourteen columns can still hold an erased person's data, because they are free text, error text or caller-chosen values and the erasure worker neither reaches nor writes them. The table below lists each one and what the rulings SC-265 and SC-271 say about it. The Red-Team's sweep of every column (SG-1) found these fourteen and no others. Each change is Wave 1 work, to be done before any real caller's data flows; until then they are named here rather than wiped. The outbox relay, when built, treats `pii_erased_at` as "do not send" (SC-265).

| Column | Ruling | What the ruling says |
| :--- | :--- | :--- |
| `call_sessions.call_objective` | SC-265 | Can hold a person's details: joins the erased state (Wave 1). |
| `needs_you_escalations.owner_response_text` | SC-265 | Can hold a person's details: joins the erased state (Wave 1). |
| `call_sessions.structured_output_schema` | SC-265 | Defined as holding no personal data and validated on write (Wave 1). |
| `call_sessions.missed_call_whatsapp_bridge` | SC-265 | Defined as holding no personal data and validated on write (Wave 1). |
| `recipient_preferences.consent_reference` | SC-265 | Defined as holding no personal data and validated on write (Wave 1). |
| `idempotency_keys.response_body` | SC-265 | Must not hold a caller's number (Wave 1); it stays until the row expires and is purged. |
| `call_sessions.webhook_url` | SC-271 | Defined as holding no personal data and validated on write (Wave 1). |
| `outbox_events.last_error` | SC-271 | Defined as holding no personal data; errors sanitized on write (Wave 1). |
| `webhook_deliveries.error` | SC-271 | Defined as holding no personal data; errors sanitized on write (Wave 1). |
| `audit_logs.target_id` | SC-271 | Defined as holding no personal data and validated on write (Wave 1). |
| `audit_logs.reason` | SC-271 | Defined as holding no personal data and validated on write (Wave 1). This design's own writer, `read_restricted_phone`, already refuses a reason that could hold a phone number. |
| `audit_logs.metadata` | SC-271 | Defined as holding no personal data and validated on write (Wave 1). |
| `idempotency_keys.idempotency_key` | SC-271 | Defined as holding no personal data; keys validated on write (Wave 1). |
| `dpdp_erasure_requests.rejection_reason` | SC-271 | Defined as holding no personal data and validated on write (Wave 1). |

Under SC-271 `audit_logs` then holds no personal data at all, which is why section 5 no longer promises to delete rows from it. The column changes above are Wave 1 work; this design records the rulings and changes nothing in the schema.

## 10. Failure modes

| Failure | Behaviour |
| :--- | :--- |
| Key service down at write time | The consent event waits on the durable path and is retried with bounded backoff. Plain numbers are never stored in its place. Past the limit it alarms, and the record simply does not exist rather than claiming consent. |
| Key service or ledger read fails at destruction | Destruction stops before anything is changed and the request stays `SCHEDULED`. The worker retries. A key is never destroyed while the number needed to reach its rows cannot be read. |
| A principal has no consent row at all | No ciphertext exists, so the number cannot be recovered. Its key, its lookup hash and its preference row are still destroyed, but rows known only by the number (a missed call, a lead) cannot be found. This can only happen when a principal was created and the consent write never followed (a crash between them). |
| Crash during erasure | Objects go first, and deleting one twice is harmless. Key and PII change in one transaction, so the database can never show one without the other. A request for a key already destroyed closes without doing anything further. |
| An object appears between the deletion step and the row locks | The destruction transaction sees it, rolls back, and raises `ErasureRetryError`. The next run deletes it too. No object's location is erased while the object still exists. |
| Decrypt attempted after destruction | Fails, because there is no key. Treated as expected, and logged. |
| New call for a number with a pending erasure | Processing for the new call uses a new key; the old one keeps its schedule. That new call is not reached by the old erasure: only calls the old principal's ledger rows claim, or finished calls with no other principal's claim, are. A call still in progress is never reached (SC-269), even in its first seconds when the new principal has no consent row yet, and the question, card and lead that hang off it stay too. The number's `recipient_preferences` row stays while the new key holds the number. |
| Destruction is due while a call of this person is in progress | SC-269. If the call is this principal's own (a ledger row claims it, or it carries their number and started before the request), destruction stops before anything is deleted, raises `ErasureCallInProgressError` and the request stays `SCHEDULED`, so the request cannot close with the person's data still on a live row. The worker runs the step again after the call ends; a row stuck in a live status is closed by the billing reconciler, which ends the wait. A call in progress that started after the request is a returning caller's: it is left alone and does not hold the step back, and the receipt counts it (`calls_left_in_progress`). |
| Two erasure requests | The second is a no-op against the same principal. |
| Concurrent appends to a chain | Advisory lock and the unique sequence key. A failed insert retries. |
| Verification mismatch | Alarm and incident. The job stops declaring that tenant's chain healthy. At an erasure's step 6 (SC-268) this is `ErasureVerificationError`: the request stays `DESTROYED`, the failure is on the record, and nothing is marked `VERIFIED`. |
| A restricted person's number is requested the old way | `read_phone` never opens a restricted person. Passing the old flag returns no number and writes a `DPDP_RESTRICTED_READ_REFUSED` audit row. The compliance path needs the compliance role and a usable reason, or it refuses (SC-269). |
| Backup restored from before an erasure | Erasure log replayed before the service opens (section 9). |

## 11. What the migration must provide (Part 2 checks these)

The migration is Role 04's, and I may not change it (brief P0-B5). Part 2 reads it and reports anything missing to the Chief Architect. It needs:

1. `dpdp_consent_audit_ledger`: `data_principal_phone_hash CHAR(64)`, `data_principal_phone_encrypted BYTEA`, `data_principal_key_id` (foreign key), `chain_seq BIGINT`, `prev_signature CHAR(64)`, `chain_key_version`, `UNIQUE (tenant_id, chain_seq)`, `retention_expires_at` with no default, `consent_purpose` restricted to a closed set, and the no-default disclosure fields.
2. `data_principal_keys`: a principal id, `tenant_id`, nullable `phone_lookup_hash` with a uniqueness rule that ignores NULL, nullable `wrapped_key`, status, `last_processing_at`, `destroyed_at`.
3. `dpdp_erasure_requests`: principal reference (not the number), status, `requested_at`, `restricted_at`, `destroy_at`, `destroyed_at`, `verified_at`, and a legal-hold citation.
4. Every mutable PII column nullable or with a fixed erased marker (P0-B2 already requires this for `caller_e164`), including `needs_you_escalations.caller_phone`, which Doc 10 declares NOT NULL.

## 12. Questions for the founder's lawyer

These expand and add to P0-V5 List 2 (items 5, 6, 8, 9, 10 and 11). Q3, Q6 and Q7 are new, raised by this design.

| # | Question |
| :--- | :--- |
| Q1 | Does destroying the encryption key satisfy "erase" under sections 8(7) and 12(3)? The Act and Rules do not define erase, and NIST is not Indian law. |
| Q2 | After its key is destroyed, is the token `data_principal_phone_hash` still personal data under section 2(t)? Is the remaining ledger metadata (tenant, call id, purpose, timestamps) personal data, and may it be kept for 7 years? |
| Q3 | Does Rule 8(3)'s one-year floor cover call recordings and transcripts (the content of processing), or only traffic data and logs? The design assumes it covers everything, the safest reading, but it costs a year of holding content. |
| Q4 | How must an erasure request made inside the floor be sequenced, and what must the person be told? Is locking the data and destroying it at the floor end enough? |
| Q5 | What is the defensible retention period for consent evidence for a company that is not a Consent Manager, given s.6(10) states no period? |
| Q6 | Before 13/14 May 2027, Rule 8(3) is not in force. Should a request made before that date be honoured immediately, with no floor? How do the SPDI Rules 2011 change this? |
| Q7 | How long may data remain in backups after erasure, and is the plan of "erased live at once, gone from backups within the retention window" acceptable? |
| Q8 | Confirm the roles: tenant as Data Fiduciary, Arohha as Data Processor, with a section 8(2) contract per tenant, and that the tenant handles requests from callers. |
| Q9 | Children's data: how do floors and erasure apply where a caller is a minor (Fourth Schedule, coaching institutes)? |
| Q10 | Does any sectoral rule require longer retention for banking, healthcare or other regulated tenants (P0-V5 List 2 items 5, 8)? |
| Q11 | Must an opt-out outlive the person's erasure as a suppression record? TCCCPR preferences and promotional opt-outs protect the person from unwanted calls, and erasing them removes that protection, while keeping any trace of the number works against section 12(3) and against the keyed-hash reasoning in section 4. Is a separate, minimal, unlinkable suppression marker allowed or required, and for how long? Until this is answered, `recipient_preferences` is wiped on erasure as section 5 records. Reversing that needs a schema change, and it is the founder's and the lawyer's decision, not an engineering one. |
| Q12 | Does "erase" reach a model checkpoint already trained on a person's audio? `prosody_finetune_dataset` rows are wiped, but a sample marked `TRAINED_IN_OPEN_LORA` has already influenced the open-weight checkpoint. `FLAG_FOR_FINETUNE` is off for real calls until a lawyer rules (SC-039), so today this cannot arise, and this question must be answered before that switch is turned on. |
| Q13 | The lead file of a campaign lists many people, and one person's erasure deletes the whole file, including the other people's copy of their own number and name (their rows in `campaign_leads` stay). Is deleting a shared file because one person asked acceptable, and does the tenant need to be told? |
| Q14 | Do `audit_logs` rows that hold no personal data still fall under Rule 8(3)'s "shall cause such personal data and logs to be erased" after a year? SC-271 withdrew this design's promise to delete rows holding personal data because such rows no longer exist. If a lawyer reads Rule 8(3) as requiring the logs themselves to go, a retention job and a delete grant (no role has one today) are needed, which is a schema change for the Chief Architect. |
| Q15 | The compliance path can read a restricted person's number with a written reason, audited. For which reasons may it be used during the restriction period (the person's own access request, a named legal hold, a regulator's order), must the person be told, and does the tenant, as Data Fiduciary, have to approve each read? The code requires a reason but cannot judge whether it is lawful. |

## 13. Rejected alternatives

| Alternative | Why rejected |
| :--- | :--- |
| Keep Doc 06's 7-year blanket retention of personal data | No basis outside the Consent Manager rule, and it probably breaches s.8(7) (P0-V5 Q9). |
| Delete ledger rows on erasure | Contradicts SC-015 immutability and breaks the chain. |
| Destroy keys immediately on every request, ignoring the floor | Conflicts with Rule 8(3) once it applies (P0-V5 Q9). Question Q6 covers the period before it applies. |
| Plain SHA-256 phone hash | Reversible by brute force over about 10 billion numbers (SC-041). |
| Global-key or tenant-key HMAC as the ledger token | Recomputable by whoever holds the key and a phone number, so it stays personal data for as long as the key exists (P0-V5 Q9). Destroying that key would break lookups for everyone. |
| Exclude the token from the chain | Satisfies a literal reading of "the chain covers no PII", but a writer could reassign consent records to other people undetected, which defeats the s.6(10) purpose. Kept as a fallback if the lawyer answers Q2 against the token. |
| Encrypt call content under the per-principal key | Content has different retention and needs different access. It would tie every transcript to this key and make all content unreadable the moment one floor expires. |
| Per-record keys | More key material and more moving parts, for no gain while the ledger's only personal datum is one phone number. |
| Reach a person's rows only through the ledger | Misses every row with no consent row: a missed call, a lead never dialled, a card with no call link. The number is the only way to find those. Rejected in favour of reading the number once with the principal's key at destruction, recorded in section 6. |
| Keep `recipient_preferences` hashes as a suppression list | Attractive for honouring opt-outs, but a surviving keyed hash is recomputable by anyone holding `K_lookup` and a number, so it stays personal data and defeats the erasure (section 4). Kept as an option only if a lawyer answers Q11 in its favour, in which case the schema needs a separate, unlinkable marker. |
| Edit a shared lead file instead of deleting it | One person's number would have to be removed from a CSV in place: parsing, rewriting and re-encrypting the object, with the risk of a partly edited file. Deleting the file loses nothing, because the file was the import source and the leads live in `campaign_leads`. |

## 14. Consequences

- Every read of the phone number in the ledger needs the key service, so it is an audited event. Destruction reads it once more, itself, and records the erasure in `audit_logs`.
- The ledger cannot be used as a search index for people. Lookups go through `data_principal_keys`. A person's rows that only hold the plain number are found by the number during destruction, which is a tenant-wide scan: no index exists for it, and its cost is measured in Sprint 3 before any index is added.
- The outbox relay, when it is built, must treat `pii_erased_at` as "do not send".
- The founder decides the retention periods. Until then the schema has no default and each write must state one.
- Backup retention and the restore runbook become compliance items for Role 08.
- A lawyer's answers to Q1 or Q2 can change this design. Section 13 records which alternatives they would bring back.
