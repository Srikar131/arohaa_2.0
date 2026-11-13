# Spec summary

The founder rulings in force on 2026-11-11, which override `docs/`. Each line names its entry in `engineering/spec-corrections.md`, which holds the full wording and is opened only to look one up.

## Price and scope
- ₹6.00 a minute, exactly 300 paise per 30-second pulse, whole paise only. 18% GST is added on top of top-ups (FR-01, FR-24).
- Outbound calls to a business's own leads are in scope, within 30 seconds of the lead arriving; bulk campaigns wait for their permissions. The founder states TRAI cleared ordinary outbound of 200 to 300 calls a day on normal Plivo numbers (FR-47). The line below describes inbound.
- Launch is inbound only, through call forwarding in phone settings or carrier apps, or a dedicated Plivo number. USSD is only a hidden legacy option (FR-04, FR-25). Outbound 1600 and 1601 routes are for verified eligible entities only (FR-30), and are not in Milestone 1.
- The shared number pool is free. A dedicated number is ₹199 a month, waived at 300 billed minutes or with a ₹1,800 top-up, and the tenant is told upfront when its carrier forces one (FR-34, FR-39).
- Spoken languages are Telugu, Hindi and English, including Tenglish and Hinglish. Tamil is next. Ingestion accepts all 8 languages (FR-12).
- The first tenant is Arohha itself (project instructions).

## What the AI may say
- The AI says it is an AI at the start of every call (project instructions).
- Every spoken price is bound to an `item_id` and every policy claim to a `policy_key`. Anything the verifier cannot confirm is not spoken: the caller hears the safe script and the owner gets the question (FR-03).
- Price, policy and opening-hours answers come only from verified sentence templates filled from the business's data. The model's free text carries no number and no policy word (FR-41, ADR-012).
- The verifier separates prices from addresses, hours, dates and phone numbers, and never lets an address number confirm a price (FR-31).

## India and vendors
- Audio, transcripts, prompts and inference stay in India on every path. If an India path fails, the call goes to a human, never abroad (FR-02).
- Cartesia and ElevenLabs are allowed in the Control Room only: the voice lab and test calls the founder starts there. Phone and customer calls stay on India-hosted engines, and neither vendor is ever a failover (FR-08, FR-46).
- Plivo is the phone provider (FR-07). Live dialing waits until the founder confirms KYC and the number (FR-33).
- `gemini-3.5-flash` with implicit caching is the default, explicit caching from 510 billed minutes a month once its P95 is confirmed, and `gemini-3.5-flash-lite` is selectable per tenant (FR-28, FR-35).
- No GPUs at launch: API-first in India, with a human bypass if the India APIs fail (FR-23). LoRA training uses open-weight models only (FR-05).
- WhatsApp stays on a local mock and never touches Meta's live API (FR-09, FR-13, FR-16). In Milestone 1 leads go to the founder by email.

## Calls and billing
- Pulses: reserve the first once the call is answered, renew at 25 s, 55 s, 85 s and so on, and wrap up in one sentence when the next cannot be reserved. Unused paise go back at call end, and the journal entry is written outside the call loop (FR-17, SC-284).
- A call ended that way is `ENDED_LOW_BALANCE`, billed for the pulses used, and a call that reserved a pulse can never be recorded as never answered (FR-43).
- An account cannot switch to prepaid while any of its calls is unsettled (FR-44).
- Redis key layout (FR-18). The low-margin alert fires at 22% below 510 billed minutes and 40% above (FR-36).

## Speed and turn-taking
- A filler plays at 320 to 450 ms when the answer is slow. The verified first clause targets P50 1,150 ms and P95 1,850 ms on the laptop, and P50 850 ms in Mumbai (FR-20). Milestone 1's working target is P50 under 1.2 s to first audio.
- Indic turns end on Silero voice detection at 350 ms of silence plus sentence-final markers (`undha`, `entha`, `cheppandi`, `kavali`, `andi`, `kya`, `hai`, `bataiye`), or after 650 ms of silence without one (FR-21, FR-29).

## How the work runs
- Phase 0 was accepted on 2026-11-11 over the Red-Team's block. Attacks 1 and 2 must pass the Milestone 1 review before the number is published beyond the founder and invited testers (FR-42).
- Milestone 1 replaces the waves. One agent per task, and one independent review per milestone against the plan's fixed checklist, adding no attack class afterwards (FR-45, FR-42).
- Test spending is up to ₹2,500 a month outside the GCP credit, in `engineering/spikes/spend-ledger.csv` (FR-45).
- A test is changed only where a ruling changed the behaviour it asserts, never to hide a real defect (FR-37, SC-289).
- This laptop has 8 GB: containers have memory limits and heavy steps run one at a time (FR-14).
- Deferred by the Milestone 1 plan, not cancelled: the remaining erasure columns (FR-38) and everything else the plan lists as out of scope.

## Still open
15 entries need the founder or a lawyer, none of which blocks Milestone 1: Google's India commitment (SC-132), Sarvam's India-only terms (SC-140), Plivo's log storage (SC-171) and per-tenant KYC (SC-180), Krisp's licence traffic (SC-164), live tap (SC-039, SC-214), retention and erasure (SC-040, SC-207), consent purposes (SC-236), open-weight licences (SC-152), webhook destinations (SC-091), enterprise SIP (SC-156), Plivo above 50 calls (SC-179) and WhatsApp's data exception (SC-212). The legal ones are answered before the number is published to strangers.
