# P0-S4: LiveKit SIP headers, pre-answer routing, security and transfer

**Owner:** Role 07 (Senior Telecom Engineer)
**Read:** Doc 04; `engineering/vendor-check/03-realtime-media.md` (Q1, Q2, experiments E-01, E-02, E-07, E-10) and `04-telecom.md`; `engineering/spec-corrections.md` (FR-04, FR-07, FR-18, SC-005, SC-071, SC-072, SC-155 to SC-158)
**May change:** `engineering/spikes/s4-sip-headers/`, `apps/voice-orchestrator/pipeline/sip_diversion_router.py`, `apps/voice-orchestrator/tests/test_sip_diversion_router.py`
**Depends on:** P0-B1 (local stack). No real calls and no paid traffic. A local SIP user agent such as SIPp or pjsua, in a container with a `mem_limit`.

## Goal

Answer the founder's question with evidence: does LiveKit SIP expose `Diversion` and `History-Info` in a way we can route on, before the call is answered?

## Read-only Plivo lookups

Using the founder's credentials in `D:\arohaa 2.0 ai\.env.local`, and checking Plivo's current official API reference first, make read-only lookups only: confirm the account's data region and KYC status if the API exposes them, and search for available Indian numbers in 040, 080, 022, 011 and 044. This closes the open item in SC-172. Hyderabad (040) matters most, because the company is in Hyderabad. Never buy or rent a number, change account settings, create a trunk or place a call. Never print the credentials.

## Experiments

- **E-01.** INVITEs with `Diversion` and `History-Info`: one line, several lines, and comma-separated values. `include_headers: SIP_ALL_HEADERS`, an explicit `headers_to_attributes` map with non-`X-` names, and `lk.sip.GetRemoteHeaders`. Which value survives repeated lines, and is the original forwarded-from number preserved? `History-Info` commonly has several entries, so this decides whether the parser can work.
- **E-02.** Hold the answer until tenant lookup finishes. Confirm the caller stays at 180 Ringing and the 200 OK follows. Measure timings. Confirm ending a call during ringing returns the expected status.
- **E-07.** TLS listener with a test certificate; SRTP required; PCMA only, PCMU only, and G.722 with G.711 offers.
- **E-10.** `TransferSIPParticipant` (REFER) and a bridge through `CreateSIPParticipant` against a local user agent. These are the two bypass mechanisms in SC-158.

## Router

Build `sip_diversion_router.py` from Doc 04 §2.1 as corrected (SC-071, SC-072, SC-155): RFC 5806 `Diversion` (`tel:` and `sip:` forms), RFC 7044 `History-Info` with correct index handling, the Plivo custom header if P0-V4 finds one, then dedicated DID by `To`. Normalizes to E.164. Reads the `diversion:e164:<number>` hash (FR-18). Headers are trusted only from allow-listed trunks. Loop guard per Doc 08:30.

Tests must include forged headers from untrusted sources, malformed headers, national number formats, and multiple diversions. Measure Redis lookup P50 and P95 from a host client to the local cluster over at least 10,000 lookups, labelled as local only (SC-005).

## Acceptance tests (paste real output)

1. For each E-experiment: the real SIP trace or logs and a plain finding.
2. Router tests pass, including every forged and malformed case.
3. Lookup P50 and P95.
4. A plain statement: can tenant routing on `Diversion` and `History-Info` work on LiveKit SIP, yes or no, and with what limits.

This is a heavy step. Run it alone, with the stack down when you finish. Commit with clear messages and no AI attribution.
