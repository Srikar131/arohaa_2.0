# Arohha Architecture

This document describes the system as corrected by `engineering/spec-corrections.md`. Numbers from the documents are hypotheses until measured. Measured results are in `engineering/measurements.md`.

## 1. System in one view

```
Caller ── carrier ── Plivo Zentrunk (Mumbai) ── SIP/SRTP ──┐
                                                           ▼
Browser/SDK ── WebRTC ──────────────────────────► LiveKit server + LiveKit SIP
                                                           │ PCM frames
                                                           ▼
                                          voice-orchestrator (Pipecat worker, one per call)
                                            VAD and turn detection (local)
                                            ASR ── Sarvam (India)
                                            LLM ── Gemini, asia-south1 only
                                            Zero-Guess Verifier (local, in memory)
                                            Pre-TTS normalizer (local)
                                            TTS ── Sarvam (India)
                                                           │
                       Valkey/Redis Cluster ◄──────────────┤ tenant lookup, pulse reservation, leases
                       PostgreSQL 16 ◄──── settler ◄───────┤ settlement stream (outside the call loop)
                       S3 + KMS (Mumbai) ◄─────────────────┘ recordings
                                                           ▲
Browser ── customer-web / superadmin-web ── api-gateway ───┘
Vendors' webhooks ─────────────────────────► api-gateway ── outbox relay ──► tenant webhooks, WhatsApp (mock)
```

## 2. Services

| Service | Path | Responsibility | State |
| :--- | :--- | :--- | :--- |
| `voice-orchestrator` | `apps/voice-orchestrator` | One Pipecat pipeline per call: routing, turn detection, ASR, LLM, verifier, TTS, barge-in, pulse renewal, disclosure. | Per-call memory only. |
| `api-gateway` | `apps/api-gateway` | Public API (Doc 07), web app API, Fact-Graph compile, vendor webhooks, compliance gate. | Stateless. |
| `billing-settler` | `packages/database/billing` | Consumes settlement streams and writes the ledger outside the call loop. | Stream offsets in Redis. |
| `billing-reconciler` | `packages/database/billing` | Dead-worker settlement, true-up after a rebuild, drift alarm. | None. |
| `outbox-relay` | `apps/api-gateway` | Delivers `outbox_events` at least once: tenant webhooks, WhatsApp cards, wallet credits. | `outbox_events`. |
| `customer-web` | `apps/customer-web` | Pages P01 to P07. | None. |
| `superadmin-web` | `apps/superadmin-web` | Pages A01 to A07. | None. |
| `sip-fallback-responder` | `infra/` | Small SIP responder in a separate zone that bridges to `fallback_human_e164` if the main SIP edge is unreachable. | None. |
| LiveKit server and SIP | self-hosted | Rooms, WebRTC, SIP to room bridge. | Redis. |
| PostgreSQL 16 | RDS | System of record: 31 tables. | Durable. |
| Valkey 7.2+ / Redis Cluster | ElastiCache | Tenant lookup, live balances, leases, settlement streams, circuit flags. | Replicated, AOF. |
| S3 + KMS | Mumbai | Recordings, uploads, voice models. | Durable. |

Each service has a short design in `engineering/designs/`.

## 3. Key data flows

**Fact-Graph.** Upload to `uploads`, Gemini extraction, owner review (handwriting always reviewed, SC-138), compile to `compiled-maps.v2`, pre-flight stress test, activate. Activation writes the `diversion:e164:<number>` hash and, where the cache minimum is met, refreshes the provider cache for that tenant (SC-134). Rollback means activating an older version.

**"Needs You" (FR-16).** The verifier or the LLM escalates. The AI tells the caller the question has been noted and confirms the caller's number. Within 2 seconds after the call, the `needs_you_escalations` row is written and a masked one-line card goes to the owner. The owner replies by WhatsApp or the web UI. The customer gets a confirmation in their language. If the owner approves, a new Fact-Graph version is compiled and activated.

**Money.** See ADR-005. Reservation is on Redis Cluster, settlement goes through a stream, and the ledger is written outside the call loop.

**S3 layout (SC-106, SC-112).** Separate buckets so training jobs cannot reach recordings:
- `arohha-prod-mumbai-call-vault/recordings/<tenant>/<yyyy>/<mm>/<call>/{caller,ai}.wav`
- `arohha-prod-mumbai-uploads/<tenant>/<upload>/<file>`
- `arohha-prod-mumbai-finetune/<tenant>/<sample>.wav`
- `arohha-prod-mumbai-voice-models/lora-checkpoints/<model>/`

## 4. Call lifecycle

### Inbound

1. The carrier delivers the call to Plivo, and Plivo sends an INVITE to LiveKit SIP. The call keeps ringing until we choose to answer.
2. LiveKit creates the room and the SIP participant. The worker attaches.
3. The worker resolves the tenant before answering (SC-155, SC-173): a dedicated DID by the called number, otherwise `Diversion`, then `History-Info`, and only from allow-listed trunks (SC-072). If no tenant resolves, the call ends before answer.
4. It loads the tenant hash, the compiled maps and the lexicon into memory.
5. It reserves pulse 1. If funds are insufficient, the LLM and TTS never start. The call is transferred to the fallback number, or ended with an alert to the owner (FR-17).
6. It answers and plays the AI disclosure. The consent record is written from the actual playout event (SC-018).
7. Turn loop, one turn at a time:
   - Turn detection marks the end of speech.
   - ASR finalizes the transcript.
   - The LLM streams the control header line and then speech.
   - The verifier checks the header and each clause against the in-memory maps. A failure aborts that clause, plays the safe escalation script and queues a "Needs You".
   - The normalizer expands numbers and applies the lexicon.
   - TTS streams audio to the room.
8. Renewal at 25 s, 55 s, 85 s. If a renewal fails, the LLM wraps up in one sentence and confirms details on WhatsApp.
9. At the end: `settle_call.lua`, then post-call work on the outbox: the escalation row, transcript redaction and storage, recording upload, webhooks, COGS audit.

### Barge-in (SC-053, SC-160 to SC-163)

Voice energy ducks the output within 120 ms. Interim ASR decides within 280 ms whether it is a backchannel or a true interruption. On a true interruption, the output queue is cleared and LLM and TTS are cancelled. Audio already past the local queue cannot be recalled, and that tail is measured. The assistant transcript is truncated to an estimated playback position, erring toward dropping words.

### Outbound

`POST /v1/calls`, then idempotency check, compliance gate (tenant's series eligibility, A2P declaration on file, hours, consent and preference records), then queue. At dial time the call is placed through the SIP trunk. On answer, the same flow runs from step 4. If an eligible service call goes unanswered, the missed-call bridge sends the card (SC-208), through the mock until the founder approves live WhatsApp.

Clinics, coaching institutes and D2C brands cannot get 1600 or 1601 today (SC-201), so outbound for those tenants waits on a lawyer's opinion. Inbound does not depend on this.

## 5. Latency budget

`T_total = T_telco_in + T_vad + T_asr_final + T_llm_ttft + T_header + T_first_clause + T_verify + T_normalize + T_tts_ttfb + T_bridge_and_telco_out`

The target is P50 ≤ 655 ms and P95 ≤ 920 ms. It is judged on the end-to-end measured distribution (SC-058). Results are in `engineering/measurements.md`.

## 6. Failure modes

No path leaves India. If a layer has no working India fallback, the call goes to a human.

| Failure | Detection | Response | Data effect |
| :--- | :--- | :--- | :--- |
| SIP edge unreachable | Plivo fails to reach the primary URI | Plivo's Fallback URI reaches the responder in another zone, which bridges to the human (SC-175). Timing unmeasured. | No AI record, carrier log only. |
| ASR down | WebSocket drop or lag over 400 ms | No working India fallback yet (SC-151): transfer to human. | Call marked `BYPASSED_TO_HUMAN`. |
| LLM down, 429 or slow | TTFT over 650 ms or errors | Delhi does not exist (SC-131). Global is forbidden. The self-hosted fallback is not built, so transfer to human. | As above. |
| TTS down | TTFB over 380 ms or error | No working India fallback yet: transfer to human. Cartesia is never a fallback. | As above. |
| Worker crash mid-call | LiveKit participant-left webhook | Control plane transfers the SIP leg to the human. The reconciler settles the call. | Settled by heartbeat. |
| Redis node failure | Client errors | Cluster failover. Requests retried once inside a bounded budget. | None. |
| Redis data loss | `WALLET_NOT_LOADED` | Rebuild from the ledger (ADR-005). A rebuild can understate a balance and can never overstate it. | True-up later. |
| PostgreSQL down | Connection errors | Calls in progress continue. Settlements wait in the stream. New activations fail. | Delayed journal. |
| Wallet empty at start | Reservation result | No LLM or TTS. Transfer, or end and alert. | No charge. |
| Wallet empty mid-call | Renewal result | One-sentence wrap-up, up to 5 seconds of unbilled grace. | Balance stays ≥ 0. |
| Verifier block | Verifier result | Safe script, then "Needs You". | Counted as an intercept. |
| Malformed header | Parser | Treated as a block (SC-036). | Counted. |
| Fallback number is the forwarded number | Loop guard | Never forward back. Pre-cached announcement and alert to owner (Doc 08:30). | Logged. |
| Vendor webhook replay | Idempotency keys | Ignored. | None. |
| Tool timeout | 1,500 ms timer | Filler at 450 ms, then a graceful callback promise. | Logged in `mcp_tool_invocations`. |

## 7. Security boundaries

**Tenant isolation.** PostgreSQL RLS is enabled and forced on every tenant-owned table. The runtime role has no bypass. Platform jobs use a separate role. Redis keys are tagged by tenant. Provider caches are per tenant, because Google isolates only by project (SC-134).

**Data residency.** All audio, transcripts, prompts and inference stay in India. Enforcement:
- Build-time check: inference only on `asia-south1` hostnames (SC-133, SC-162).
- Network: a production egress allow-list contains only approved India endpoints.
- Red-Team audits every URL and egress rule.
- Observability is self-hosted in India. Logs never contain transcripts or prompts.
- Cartesia sits behind a feature flag limited to the Call Lab and Voice R&D with synthetic or owner-typed text (FR-08).

Open founder decisions that touch this boundary are SC-132 (Gemini on-demand), SC-140 (Sarvam contract), SC-164 (Krisp), SC-171 (Plivo call logs) and SC-091 (tenant webhooks).

**SIP.** Headers are trusted only from allow-listed trunks. TLS and SRTP on trunks. Real mutual TLS is not available from LiveKit (SC-156).

**Tenant-supplied URLs.** HTTPS only, with private and metadata ranges refused at registration and at connect time (SC-090).

**PII.** Encrypted per principal with a destroyable key. Transcripts are redacted before storage or webhooks. WhatsApp cards carry only a masked one-line summary (FR-13).

**Secrets.** Local: untracked env files. Production: a managed secret store in Mumbai.

**Mocks.** Refused in production at start-up, and absent from production images.

**Staff access.** A07 live tap and whisper are limited by role, reason and time, and every action is audited (SC-039, pending the founder).

## 8. Capacity

- Voice workers: plan on 20 to 25 concurrent calls per `c7i.2xlarge` until a load test says otherwise (SC-190).
- Plivo: 50 concurrent calls account-wide by default, with excess rejected. Enterprise from ₹1,00,000 per month.
- Sarvam: 20 concurrent speech-to-text sockets on pay-as-you-go, 100 on Pro and Growth.
- Gemini in `asia-south1`: no published capacity. Standard pay-as-you-go on a single region has the highest likelihood of 429 errors under load.

## 9. Cost

Fixed monthly costs and per-minute costs are in `engineering/cost-model.md`.

## 10. Known limits

- One owner mobile number maps to one tenant (SC-107).
- Inbound has a single carrier dependency (SC-176).
- The speech vendors have no working India fallback yet (SC-151), so an outage sends every call to a human.
