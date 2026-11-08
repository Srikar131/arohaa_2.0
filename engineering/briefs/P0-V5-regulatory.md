# P0-V5: TRAI, DoT, DPDP, WhatsApp and payments check

**Owner:** Role 09 (Compliance and Security Lead)
**Read:** Docs 01, 04, 06, 09, 10; `engineering/spec-corrections.md`; `engineering/briefs/README.md`
**May change:** `engineering/vendor-check/05-regulatory.md` only
**Goal:** Verify every TRAI, DoT and DPDP claim in the documents against current official text. This is an engineering reading of the text, not legal advice, and it must say where a lawyer is needed.

## Questions

**DoT**
1. Docs 01:49 and 04:9: what exactly did DoT direct in March to April 2024 about USSD call forwarding? Which codes, which date, and is it still in force? Does it affect forwarding set through phone settings (Doc 04:14)? Find the actual circular or an official DoT statement.

**TRAI**
2. Docs 01:11, 06:9-11: what does current TRAI text (TCCCPR 2018 and its 2025 amendments, and any later direction) say about the 140 series and the 1600 and 1601 series? Who is eligible for 1600 or 1601, and specifically: can a clinic, a coaching institute or a D2C brand get one, or only regulated financial entities and government? Doc 06:11 says "Commercial Enterprises".
3. Calling hours for promotional calls (Doc 06:10 says 9 AM to 9 PM). DND and preference checks. Digital consent requirements. What "DLT" requires for voice calls, whether a `dl_template_id` applies to voice, and how an AI platform fits (principal entity, telemarketer).
4. Rules on pre-recorded, auto-dialled or AI voice calls: any prior-approval or disclosure rule that applies to Doc 01:60-68 playbooks.
5. Fines in Doc 06:9 (₹2 to ₹10 lakh): who pays them and what for? Consequences for senders.
6. Doc 06:58: can customers really not call back 160-series numbers?

**DPDP**
7. Doc 06:3 and title: is there a "DPDP Act 2026"? Find the Act (2023) and the Rules as notified, with exact commencement dates for each part. Is "Consent Manager Framework effective Nov 13, 2026" right, and when do the main obligations start?
8. Doc 06:12: does DPDP require data localization or AI disclosure? What does it say about notice, consent, legitimate uses, erasure (section 12), retention limits, breach notification, children's data, and cross-border transfer?
9. Doc 06:75, 06:105: where would a 7-year retention period come from? Is there any legal basis, and how does it interact with erasure? Is cryptographic erasure recognized anywhere official? How do inbound callers give consent under the Act when a business's AI answers?

**Live tap and recording (Doc 09:122, Founder's known problem)**
10. Are there official rules on call recording, live monitoring by staff, and supervisor whisper in India (Telecommunications Act 2023, DPDP, TRAI, RBI for BFSI)? What disclosure or consent should be given?

**WhatsApp and payments**
11. Meta WhatsApp Cloud API: official statements on where message data is stored and processed, and whether a local storage option exists for India. Utility template prices for India (Doc 05:30 assumes ₹0.125). Template approval and business verification lead times.
12. Razorpay: UPI AutoPay mandate support, fees (which are missing from Doc 05's COGS), onboarding documents and lead time.

**Lead times**
13. DLT registration for voice, 140 and 1600-series allocation: official process and realistic timing.

## Acceptance tests

- Every question has a verdict and a source URL to the official text, or `UNVERIFIABLE` with the reason.
- The file ends with two lists: claims in Doc 06 and Doc 04 that must be corrected, and questions that need an Indian lawyer before launch.
