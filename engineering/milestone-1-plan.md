# Milestone 1: the first real call

**Status:** approved by the founder on 2026-11-11 (FR-45), with the answer templates of FR-41 added as piece 9.

## Goal
Someone dials Arohha's own phone number from an ordinary mobile. The AI says it is an AI, answers questions about Arohha in Telugu, Hindi or English from a verified fact list, and hands anything it cannot verify to the founder as a lead. Arohha is its own first tenant.

## Step 0: close Phase 0 (half a session)
- Stop the Red-Team re-run (P0-R4) and release the heavy-step lock.
- Run the full suites once on `p0-integration`. Merge it to `main`.
- Move every open finding to a known-issues list in `STATUS.md`. None of them blocks a pilot on our own number.
- Write `engineering/spec-summary.md`: the founder rulings on one page.
- Remove the 15 worktrees once merged.

## What gets built
| # | Piece | Notes |
| :--- | :--- | :--- |
| 1 | Mumbai server | One GCP VM in `asia-south1`, about 8 GB RAM, Docker. Postgres, Redis, LiveKit and the worker on the same machine |
| 2 | Phone in | Plivo number → Plivo SIP trunk → LiveKit SIP → worker. Inbound only |
| 3 | Voice loop | Sarvam speech-to-text → `gemini-3.5-flash` in `asia-south1` → verifier → Sarvam text-to-speech. Streaming end to end |
| 4 | Arohha's fact list | Hand-written and loaded by a script: what Arohha is, price, languages, how setup works, what it cannot do yet. No ingestion pipeline |
| 5 | Disclosure and consent | Spoken at the start of every call, with a row recorded |
| 6 | Turn-taking | The Indic end-of-turn rules already ruled on (FR-21, FR-29), plus the filler when the answer is slow (FR-20) |
| 7 | Lead capture | An unverified question or "I want to sign up" saves the caller's question and number, and emails the founder. WhatsApp stays off |
| 8 | Call log | One plain page: each call's transcript, per-turn timings, verifier blocks, and a link to the audio |
| 9 | Answer templates (FR-41) | Price, policy and opening-hours answers are spoken only from fixed sentence templates filled from the fact list, in Telugu, Hindi and English. The model picks the template; its free text carries no number and no policy word. The founder or a native speaker reviews the templates |

Already built and reused as is: database, tenant isolation, verifier, pulse engine, mock gate.

## Not in this milestone
Onboarding and ingestion, wallet top-ups and payments, both web apps beyond the call log page, WhatsApp, outbound, Surfaces B and C, the remaining erasure columns, Terraform, barge-in below 120 ms, any second tenant. Calls are metered by the pulse engine but nobody is charged.

## Done when
1. Ten calls in a row from a real mobile connect and complete, across Jio and Airtel.
2. In 30 test calls (10 per language, mixed with Tenglish and Hinglish), no price or policy is spoken that is not in the fact list.
3. Caller stops speaking to first audio is measured on real calls and reported as P50 and P95. Working target: P50 under 1.2 s.
4. End-of-turn is detected correctly on at least 85% of Telugu and Tenglish turns in those calls.
5. Every unanswered question reaches the founder by email within a minute of the call ending.
6. The founder listens to five recordings per language and writes down what sounds wrong. That list is Milestone 2.

## Review checklist (fixed, run once at the end)
Cross-item price swap, unverified yes/no policy answer, disclosure skipped, call continues after the wallet is empty, audio or text leaving India, a stand-in vendor active on the server.

## What the founder needs to do
1. Finish Plivo KYC and buy one number (080 or 022 today; 040 is not offered).
2. Create the GCP project with billing on the free trial, and confirm in the billing console that the credit covers Vertex AI.
3. Write Arohha's facts: about 20 lines on what you want the AI to say and promise.
4. Free at least 20 GB of disk on the laptop.

## Cost
The server runs at roughly $50 to $70 a month from the GCP credit. Gemini usage also draws from the credit. Sarvam and Plivo are outside it: expect a few hundred rupees for the number and under ₹1,000 of test calls.

## Risks
- Plivo KYC is the only thing that can hold up the first call. Until it clears, the same loop is tested through a browser call on LiveKit.
- The free trial may limit Gemini's request rate. Phase 0 saw rate-limit errors on pay-as-you-go.
- Sarvam has no India fallback. If it is down, the call forwards to the founder's mobile.
- Before the number is published to strangers, the open legal questions on recording and consent need an answer. Calls with the founder and invited testers do not wait for that.

## Milestone 2, in outline
Fix what the recordings show: turn-taking, latency, voice and wording. Then publish the number as the live demo.
