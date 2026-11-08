# P0-V4: Plivo, Indian telecom and forwarding check

**Owner:** Role 07 (Senior Telecom Engineer)
**Read:** Docs 02, 04, 05, 08, 09, 10, 12; `engineering/spec-corrections.md` (especially FR-02, FR-04, FR-07); `engineering/briefs/README.md`
**May change:** `engineering/vendor-check/04-telecom.md` only
**Goal:** Find out whether Plivo can do what Doc 04 assumes in India, and what the real numbers, costs and lead times are, from official sources as of today.

## Questions

**Plivo in India**
1. Does Plivo offer SIP trunking (Zentrunk or otherwise) that terminates Indian inbound calls on our own SIP endpoint? Are there India-specific restrictions (for example, inbound only, outbound only through specific routes, IP-to-PSTN rules)?
2. Where is call media handled for Indian calls? Are there PoPs in India, and can media be pinned to India (FR-02)? Where are recordings and call logs stored?
3. Which Indian number types does Plivo sell: city landline DIDs (040, 080, 022, 011, 044), 10-digit mobile VMNs, toll-free, 140-series, 1600-series? Documents and verification required, and lead times. (Docs 04:25, 09:81, 09:104)
4. On a forwarded call, does Plivo pass `Diversion` or `History-Info` through to the customer's SIP endpoint? Are there custom headers (`X-PH-*`) that carry the original called number? Docs and API references, please. This decides whether the shared-DID design in Doc 04 §2 can work at all, or whether each tenant needs a dedicated DID.
5. Failover: does Plivo support a secondary SIP endpoint or fallback when our SIP cluster does not answer (Doc 08:25-30, the 1500 ms bypass)? Can it send a call to a phone number in that case? Can we control the timeout?
6. Official India prices: inbound and outbound per minute, billing pulse, number rental, trunk or channel fees. Doc 05:25 assumes ₹0.20 per 30-second pulse. Concurrency limits per trunk.

**Other trunks**
7. Airtel IQ and Tata Tele (Docs 02:16, 08:14, 12:79-81): is SIP trunking on them available to a company like ours? What does onboarding need, and how long? Would they work as the India secondary trunk?

**Forwarding reality**
8. Doc 04:16-17 phone paths: do current iOS and Android official help pages match (`Settings > Apps > Phone > Call Forwarding` on iOS)? Does iOS offer conditional forwarding at all, or only unconditional? This matters, because Doc 04:17 assumes busy and unanswered forwarding.
9. Official MyJio and Airtel Thanks call-forwarding features (Doc 04:21). Is there an official help page for each?
10. When a forwarded mobile call crosses from the mobile network to a landline or DID on another carrier, is the original called number preserved by Indian carriers? Anything official (TRAI, carrier interconnect documents, Plivo notes). Mark `UNVERIFIABLE` if only real SIM tests can answer, which is what Doc 04 §3 requires anyway.

**Lead times**
11. Realistic official lead times for an Indian SIP trunk, DIDs, and 1600-series allocation (cross-check with P0-V5 where needed).

## Acceptance tests

- Every question has a verdict and a source URL, or `UNVERIFIABLE` with the reason.
- The file ends with a plain statement: can the Doc 04 §2 shared-DID Diversion design work on Plivo as documented, yes, no or unknown until tested, and what fallback design applies.
