# Status

**Scope:** on 2026-11-13 the founder asked for the whole product to be built end to end, all screens included, then handed to testing. The approved build order has seven steps; Milestone 1's rows are folded into steps 1 and 2. The seven founder decisions and the "ask first" list are unchanged.
**Last updated:** 2026-11-22. **Test spending:** about ₹874 recorded so far, of ₹2,500 a month outside the GCP credit (FR-45).

## Build order
Revised on 2026-11-14 after the founder explained speed-to-lead (FR-47). 1. Control Room and voice (done for now). 2. **Finish the call path** (in progress): consent, billing, turn-taking, the phone line in and out. 3. Logins and the real API, with a lead intake webhook. 4. Business dashboard built around leads: leads arriving, the outbound call within 30 seconds, outcomes, conversions and revenue, plus talk-to-teach onboarding and a guide agent. 5. Lead connectors, most-used first. 6. Numbers and call forwarding. 7. Personal assistant for individuals. 8. Remaining admin pages. 9. CSV campaigns (off until their permissions exist), ingestion, payments, WhatsApp. 10. Handover to testing, fixes, production hardening. Lead generation for businesses stays deferred.

## Done
- Phase 0, accepted by the founder on 2026-11-11 (FR-42). Rulings FR-01 to FR-45 are in `engineering/spec-summary.md`.
- Milestone 1 rows 1, 3, 4 and 9: the Mumbai server (project `arohha2`), the voice loop on real Sarvam and Gemini, Arohha's fact list (version 1 active) and the answer templates.
- **Step 1, the Control Room (2026-11-13).** Every call writes a row and a two-channel recording on the server. The console (`apps/superadmin-web`) runs on the server behind a password: Overview, Live call, Calls with a waveform player, Voices and models, Tenants. Checked on the server with a real call in Telugu and English through the console: both answered correctly, caller wait 1.70 s and 1.85 s.

## In progress
Step 2, the call path. Done on 2026-11-13: a question the agent cannot answer becomes a Needs you item in the Control Room. Next: the consent row at the start of a call, pulse billing wired into the call, then turn-taking rules and the filler. Email of leads waits on the founder choosing an email service. Voice state when tuning stopped: the founder's test calls sound good to him; on the server `sarvam-105b-conversations` with a Cartesia voice had waits of 1.11 s and 0.97 s, and Gemini follows the template rules a little more reliably.

## Blocked
- **Inbound calls do not reach the server (checked 2026-11-22).** Plivo's records show two attempts to deliver a call to `8.234.78.146:5060`, on 13 and 14 Nov, both ended `request_timeout_customer` (code 4170): Plivo got no reply. The first came before LiveKit SIP was started. Cause found on 2026-11-22 with two test calls: Plivo delivers the inbound call from its United States data centres (`13.52.9.100` California and `18.214.109.141` Virginia, both inside Plivo's published Zentrunk ranges), over TCP, and the firewall refuses them because only Plivo's India ranges are allowed. Outbound leaves through Plivo's India address. The firewall was not opened: that would carry call signalling through the US, against founder decision 2. It needs Plivo to deliver this number's inbound calls from its Mumbai region (account data region or trunk setting), which the founder has to raise with Plivo support. To switch back, set the trunk's primary URI to `Avishkar-inbound` again.
- **Outbound works:** "Call my phone" rang the founder's mobile on 2026-11-14 and the agent held a 90-second conversation.
- **Other founder tasks:** 20 GB of free disk on the laptop. A key for ElevenLabs. An email service for sending leads and Needs you items.
- **Laptop memory:** about 0.8 GB free, so the console is built on the server, not here.

## Next step
Fix inbound: the founder asks Plivo support to deliver inbound calls for the number from the India region, then one test call. Meanwhile the consent row and billing in the call (designed on 2026-11-22, not yet written), and calls to leads.

## Known issues
None blocks a pilot on Arohha's own number.
- **Attacks 1 and 2 (RT4-01 to RT4-07).** New phrasings get a wrong price or a false "yes" past the verifier. Closed by the templates (FR-41). They must pass the Milestone 1 review before the number is published (FR-42).
- **140 tracked failing tests** in `tests/adversarial/carried_into_milestone_1.txt`, one block per finding RT4-01 to RT4-19 (SC-289). Each line goes when its fix lands. CI fails if a listed test starts passing or anything else fails.
- **Opening hours** (RT4-08, RT4-09, RT4-14, RT4-18, RT4-19) and **over-blocks of true answers** (RT4-06, RT4-10 to RT4-13, RT4-15, RT4-16): moved under templates by FR-41.
- **SG4-1:** a call that reserved pulses can be written as never answered. FR-43 adds `ENDED_LOW_BALANCE` and a database guard, in Milestone 1.
- **RT4-17:** switching to prepaid leaves unsettled calls at the old price. FR-44, deferred until billing modes are in scope.
- **The worker's billing duties:** write the call row before the first reservation, reserve only once answered, renew on schedule, pass the right price, and stamp `settled_at` on every call end (SC-266, SC-284, SC-286).
- **The turn loop:** per-turn state for the verifier (SC-287, first test the split time span), `recent_item_ids` (SC-256), spellings and prompt fixes (SC-275, SC-277).
- **Erasure:** 14 columns not yet wiped (FR-38), no one-way guard on erased-state columns, the outbox ignores `pii_erased_at`, and SC-271 to SC-274. Deferred by the plan.
- **Grants and tests:** `arohha_platform` can update `prosody_finetune_dataset` including `tenant_id`; there is no dedicated compliance database role; `billing_support.wipe_cluster` uses `FLUSHALL`; SRV_010 needs the short form `रूट कैनाल`; CI does not run `tests/adversarial/part2`.
- **Voice loop:** the caller waits about 1.8 s (target 1.2 s); Gemini's first text has swung between 0.5 s and several seconds or a timeout on both models (the worker gives up after 4 s and speaks the safe script); each language has its own voice (Sarvam has no persona that speaks all three); a speech vendor failure ends the call.
- **Interruption:** it trusts Sarvam's speech detection, so on laptop speakers without headphones the agent can hear itself and stop; the Control Room has a switch to turn it off. Not yet tried by a person or on a phone line. A sentence cut short loses up to 0.3 s when the agent carries on after "hmm". Sarvam can split one sentence into two at a pause, which reads as two turns.
- **Engines:** ElevenLabs is not built (no key yet). The founder's Sarvam clone "srikar" is refused by Sarvam because its reference clip is 17.9 s and the limit is 15 s; it has to be made again. Cartesia runs on test calls only; the worker refuses to start if a default engine is not India-hosted. The phone leg, when built, must never take an engine choice from outside. Only Telugu, Hindi and English are wired; the other Indic languages the founder wants come later, each needing its sentences, voices and a native check.
- **Mood:** the model is told to notice an annoyed or rude caller from their words. It cannot hear tone of voice: speech-to-text gives it text only.
- **Wording:** the escalation (safe script) sentences are still the formal drafts, because the verifier recognises their exact form. The model's free text can still describe benefits that ABOUT does not list.
- **Control Room:** one shared operator password, no per-person accounts yet (step 3). Reached only through the tunnel. Test calls are never settled, so their rows stay unsettled until billing is wired in (step 2). A call whose worker dies stays "In progress". Recordings have no retention limit and no backup. The transcript masks only digit runs of 8 or more.
- **Templates (row 9):** digits are spoken as digits, a percentage cannot be spoken (GST's 18 percent), a "no" must be a plain denial, and all Telugu and Hindi wording awaits the native review. Details in `engineering/handover.md`.
- **Not yet proven:** a full stack start, the production images since the latest fixes, barge-in, real carriers, Valkey, Telugu and Hindi phrasing by a native speaker.
- **For production:** Redis `maxmemory-policy noeviction` and `REVOKE ... FROM PUBLIC` on the managed database. The 15 open legal and vendor questions are in `engineering/spec-summary.md`.
