# Status

**Scope:** on 2026-11-13 the founder asked for the whole product to be built end to end, all screens included, then handed to testing. The approved build order has seven steps; Milestone 1's rows are folded into steps 1 and 2. The seven founder decisions and the "ask first" list are unchanged.
**Last updated:** 2026-11-13. **Test spending:** about ₹874 recorded so far, of ₹2,500 a month outside the GCP credit (FR-45).

## Build order
1. **Control Room and voice fixes** (in progress). 2. Finish the call path: disclosure and consent, turn-taking and filler, interruption, lead email, billing, phone in. 3. The real API with login. 4. Customer app, 7 pages. 5. The remaining admin pages. 6. Ingestion, payments, WhatsApp, webhooks. 7. Handover to testing, fixes, production hardening.

## Done
- Phase 0, accepted by the founder on 2026-11-11 (FR-42). Rulings FR-01 to FR-45 are in `engineering/spec-summary.md`.
- Milestone 1 rows 1, 3, 4 and 9: the Mumbai server (project `arohha2`), the voice loop on real Sarvam and Gemini, Arohha's fact list (version 1 active) and the answer templates.
- **Step 1, the Control Room (2026-11-13).** Every call writes a row and a two-channel recording on the server. The console (`apps/superadmin-web`) runs on the server behind a password: Overview, Live call, Calls with a waveform player, Voices and models, Tenants. Checked on the server with a real call in Telugu and English through the console: both answered correctly, caller wait 1.70 s and 1.85 s.

## In progress
Step 1's voice fixes. Done on 2026-11-13 after the founder's first long call: the caller can interrupt the agent, the call keeps one language until the caller really changes it, a whole answer is spoken in one voice, the model answers only what was asked, and the Telugu and Hindi sentences use everyday words (fact list version 2). Checked on the server with a recorded caller who cut in mid-answer in Hindi and then said only "Oh". Still open: the Gemini stalls and the wait of about 1.8 s against 1.2 s (about 850 ms is Sarvam's end-of-speech window, about 650 ms Gemini's first text).

More engines in the Control Room (2026-11-13, FR-46): Sarvam's chat models, voices cloned in the Sarvam account, and Cartesia with the founder's four clones can be chosen for a test call and compared in the voice lab. Measured on the server: `sarvam-105b-conversations` gives its first text in about 0.1 s against 0.7 to 1.3 s for Gemini, and a test call on it with a Cartesia voice had waits of 1.11 s and 0.97 s, inside the 1.2 s target. On five typed questions it followed the template rules less reliably than Gemini (2 of 5 ended in the safe script against 1 of 5). The founder now compares models and voices by ear.

## Blocked
- **The founder's tasks:** Plivo KYC and one number (blocks phone in). 20 GB of free disk on the laptop. A native Telugu and a native Hindi reviewer for the spoken sentences.
- **Laptop memory:** about 0.8 GB free, so the console is built on the server, not here.

## Next step
The founder opens the Control Room (`powershell -ExecutionPolicy Bypass -File scripts\join-call.ps1`, password on the server in `.secrets/console.env`) and makes test calls in all three languages. Then the voice fixes, then step 2.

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
