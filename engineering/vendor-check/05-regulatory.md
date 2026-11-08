# P0-V5: TRAI, DoT, DPDP, WhatsApp and payments check

**Owner:** Role 09 (Compliance and Security Lead)
**Brief:** `engineering/briefs/P0-V5-regulatory.md`
**Checked on:** 2026-11-08. All URLs below were opened or downloaded on that date unless the entry says otherwise.
**Status of this document:** an engineering reading of official text. It is not legal advice. Where a lawyer is needed, the entry says so, and the file ends with the list of questions for an Indian lawyer before launch.

---

## Summary in plain language

Several things in the specs are materially wrong, and some rules the documents rely on have changed very recently (including 7 May 2026, 18 September 2026 and 4 November 2026), so the regulatory section of the specs should not be built as written.

1. **USSD call forwarding is no longer suspended by DoT.** The March 2024 circular (`*401#`, from 15 April 2024) was superseded by a DoT circular of 7 May 2026, effective 1 July 2026, which allows activation "through any available mode of communication, including USSD, customer care, mobile app or device settings" and makes the carrier send an activation SMS. Phone-settings forwarding was never suspended. FR-04 still stands as a product decision, but its stated legal reason is out of date.
2. **Clinics, coaching institutes and D2C brands cannot get 1600 or 1601 today.** 1600 is exclusively for Government and BFSI entities. 1601 exists since June 2026 for "sectors other than BFSI and Government", but TRAI has opened it only to Utilities and to Logistics and Courier companies (Phase I, Direction of 10 August 2026). Doc 06:11 ("Commercial Enterprises") and Doc 01's 1601 playbooks are wrong for our launch customers. Those customers have to make service calls from ordinary numbers (pre-declared as A2P, see item 4) and promotional calls from 140-series numbers. Whether ordinary numbers are compliant for service calls under regulation 3(1) is a lawyer question (the regulation is strict, the regulator's own text says the practice continues).
3. **The promotional calling window is 10:00 to 21:00 by default, not 9:00 to 21:00.** TCCCPR 2018 Schedule II makes the 08:00 to 10:00 band default OFF. Doc 06:10, Doc 06:37 and Doc 09:77 need correcting. The 09:05 "next morning" queue time would itself be a violation.
4. **AI voice calls are expressly regulated now as Application-to-Person (A2P) calls.** The Third Amendment of 18 September 2026 defines A2P calls to include "pre-recorded/artificial voice technologies" and requires every sender to declare them to the originating operator in advance, recorded on the DLT platform. An undeclared call is treated as unsolicited commercial communication. This comes into force 60 days after Gazette publication, about 17 November 2026. It is a declaration, not a content pre-approval, and I found no rule that requires telling the caller "this is an AI" (the disclosure is good practice and a product choice).
5. **The DPDP Act is the 2023 Act, not "2026".** The DPDP Rules were notified on 13 November 2025 (Gazette of that date). Consent Manager registration starts 13 November 2026 (next week, possibly the 14th, the Gazette date is ambiguous). The main obligations (notice, consent, retention, erasure, breach, children) start **18 months after publication, 13 May 2027 (or 14 May)**. Until then the older SPDI Rules 2011 still apply.
6. **DPDP does not require data localisation or AI disclosure.** Cross-border transfer is allowed unless the Government restricts it, with additional limits possible for Significant Data Fiduciaries. FR-02 (India-only) is our own founder rule and is stricter than the law.
7. **The 7-year retention has no basis in DPDP for a company like ours.** The only "seven years" in the DPDP Rules is the record-keeping obligation of a registered Consent Manager (First Schedule Part B, item 4(c)). The Act requires erasure once the purpose is over unless another law requires retention, and the Rules set a one-year minimum for personal data and logs. Doc 06:105's blanket 7 years for encrypted phone numbers is unsupported and probably conflicts with section 8(7).
8. **The ₹2 lakh to ₹10 lakh fines fall on telecom operators, not senders.** Under TCCCPR they are financial disincentives on Access Providers for misreporting complaint counts. Senders face something worse in practice: for complaints handled as unregistered (which is how ordinary-number calls are likely to be treated), immediate suspension at the complaint threshold, barring of all their telecom resources for 15 days, then disconnection and blacklisting for a year, and on a shared trunk that hits every tenant. This is the biggest operational risk found in this check.
9. **Live tap has no specific rule in India's telecom or data law.** Recording is "processing" under DPDP. Telecom Act section 42 makes unlawful interception an offence, without saying what "unlawfully" means for private monitoring. The whisper feature has no official rule either way. SC-039's proposed safeguards are the right direction, and a lawyer has to confirm the disclosure wording.
10. **WhatsApp:** Meta states Cloud API processes messages in Meta data centres. A Local Storage option pins data at rest in India (region `IN` is supported), but data in use can still be processed elsewhere for up to 60 minutes and the contact book is global. India utility template list price is **₹0.115** (effective 1 October 2026), versus Doc 05:30's ₹0.125, and utility messages inside the 24-hour window became chargeable on 1 October 2026.
11. **Razorpay:** UPI AutoPay is supported. Its pricing page shows 2% plus 18% GST as the standard rate, including a 2% platform fee on UPI, and says UPI Autopay pricing is "customized". This cost is missing from Doc 05's COGS.

Decisions needed from the Founder: Q2 (launch customers cannot use 1601, and the interim position for their service calls, which also touches the FR-13 missed-call bridge), Q9 (retention period), Q10 (finalising SC-039 for live tap) and Q11 (WhatsApp in-use processing against FR-02, before FR-09 is ever lifted).

---

## How this check was done

Official sources were fetched directly. Government and regulator PDFs were downloaded and their text extracted. Scanned or image-only PDFs were rendered to images and read page by page (the DoT letter of 23.12.2024). Several official PDFs were produced by scanning, so their text layer contains OCR errors. Quotes below silently fix only obvious OCR defects (for example, `l40xx` is printed as `140xx`, `1601 xx` as `1601xx`, a broken word rejoined). Anyone relying on a quote for a filing should check the PDF page given in the citation.

Pages that could not be read are marked `UNVERIFIABLE` and the reason is given. Vendor marketing pages are used only where nothing official exists, and are labelled. No account was created, no form was submitted, and nothing was paid for.

---

## DoT

### Q1. USSD call forwarding (Docs 01:49, 04:9, 04:14)

**Claim or question.** Docs 01:49 and 04:9 say DoT suspended USSD-based unconditional call forwarding (`*401*`, `*21*`) on 15 April 2024 to curb SIM-swap and OTP fraud. Doc 04:14 relies on forwarding through phone settings being legal and active.

**What the official source says.**

- DoT circular, File No. 800-33/2023-AS.II, dated 28.03.2024, addressed to all licensees, subject "Temporary Suspension of USSD based Call Forwarding Facility":
  > "It has come to notice of the Department that USSD based call forwarding facility (most commonly as *401# services for unconditional call forwarding services) is being misused in some unwarranted activities."
  > "... all licensees shall discontinue the existing USSD based call forwarding services with effect from 15.04.2024 till further notice. All existing subscribers who have activated USSD based call forwarding service may be asked to reactivate call forwarding services through alternative methods to ensure that such services are not activated without their notice."
  The circular names only `*401#` ("most commonly"). `*21*` is not named. It gives no SIM-swap or OTP rationale, only "misused in some unwarranted activities".
- DoT, File No. 800-33/2023-AS.II, dated 7 May 2026, "Safeguards against misuse of call forwarding facility", to all licensees with access service:
  > "... the addressees are hereby directed to ensure adoption/implementation of the following measures with effect from 1.7.2026:
  > (a) A subscriber may initiate the call forwarding facility through any available mode of communication, including USSD, customer care, mobile app or device settings.
  > (b) On successful activation of call forwarding on a mobile number, at the instance of the subscriber, the licensee shall send forthwith a message intimating such activation on such mobile number, under the licensee's official SMS header, while specifying the mobile number to which call forwarding has been activated and the manner in which she/he may deactivate such call forwarding.
  > (c) The licensee shall maintain logs of all such call forwarding activations and deactivations for a minimum period of one year ..."
  > "3. On implementation of the above measures, the instructions issued vide order of even number, dated 28.3.2024 shall stand superseded."

**Source URL and date checked.**
- https://www.dot.gov.in/static/uploads/2025/07/16d497f8077ad0b9225d79cdab4b9ab1.pdf (circular of 28.03.2024, same text also at https://www.dot.gov.in/static/uploads/2026/02/b5de3272e5a3883f735a2505eccae930.pdf), checked 2026-11-08.
- https://www.dot.gov.in/static/uploads/2026/05/17e775c741979ab3eccb1047387888cd.pdf (circular of 7 May 2026), checked 2026-11-08.

**Verdict.** `CHANGED`. True for April 2024 to about June 2026. From 1 July 2026 DoT permits USSD as one mode, among others, once a carrier has implemented the SMS and logging measures. Doc 04:14 (phone settings) is correct: phone settings were never covered by the 2024 suspension, and the 2026 letter names "device settings" as a permitted mode. Whether each carrier has actually re-enabled USSD is `UNVERIFIABLE` from official text, because the letter supersedes the 2024 order only "on implementation" and I found no statement of carrier status.

**Impact on the specs.** Docs 01:49 and 04:9-11 misstate the current position. The SA-03 wording ("DoT restricted USSD ...") and "DoT-Compliant" branding must change. FR-04 is unaffected because it is a founder product decision, and it remains sensible: DoT's own letter of 7 May 2026 records that "subscribers are induced to use USSD codes, phishing links or social engineering so that incoming calls get forwarded to the mobile numbers of fraudsters". Doc 04:9's statement that cybercrime advisories warn about `*21*` and `*401*` was not confirmed from an official source in this check (only news reports of a January 2024 DoT advisory about `*401#` were found). New fact: from 1 July 2026 the carrier sends the owner an activation SMS naming the forwarding number. Onboarding should warn owners to expect it, and the loopback flow should mention it.

**Proposed ruling.** "Docs 01:49, 04:9-11: the DoT USSD suspension of 28.03.2024 is superseded by DoT circular 800-33/2023-AS.II of 7 May 2026, effective 1 July 2026, on carrier implementation. FR-04 stands as a product decision, with phone settings, carrier app and dedicated number as the supported paths. Product copy must not say USSD is banned. Onboarding tells the owner to expect the carrier's activation SMS. Real-carrier behaviour is established by the Doc 04 §3 SIM matrix, not assumed."

---

## TRAI

The instruments that matter are: the Telecom Commercial Communications Customer Preference Regulations 2018 (TCCCPR, 6 of 2018), the Second Amendment of 12 February 2025 (1 of 2025), the Third Amendment of 18 September 2026 (5 of 2026), the Fourth Amendment of 4 November 2026 (9 of 2026), and TRAI Directions of 19 November 2025, 16 December 2025 and 10 August 2026.

Sources used in Q2 to Q6, all checked 2026-11-08:
- TCCCPR 2018: https://www.trai.gov.in/sites/default/files/2024-09/RegulationUcc19072018.pdf
- Second Amendment: https://www.trai.gov.in/sites/default/files/2025-02/Regulation_12022025.pdf
- Third Amendment with Explanatory Memorandum (EM): https://www.trai.gov.in/sites/default/files/2026-09/Regulation_18092026.pdf
- Fourth Amendment: https://www.trai.gov.in/sites/default/files/2026-11/Regulation_TCCCPR_04112026.pdf
- List of amendments: https://trai.gov.in/release-publication/regulations/amendments-page/7617

### Q2. 140, 1600 and 1601 series and who is eligible (Docs 01:11, 06:9-11)

**Claim or question.** Doc 06:10-11: 140-series "Mandatory for all Promotional calls"; 1600/1601 "Mandatory for Transactional & Service calls by BFSI, Regulated Entities, and Commercial Enterprises". Doc 01:62, 01:65: outbound via "1601/140-series compliant trunk", "1601-series call". Specific question: can a clinic, coaching institute or D2C brand get 1600 or 1601?

**What the official source says.**

*140 series.* TRAI press release 91/2026, 10 July 2026:
> "TRAI has mandated the use of 1600xx series numbers for service and transaction calls by regulated entities of BFSI sector i.e. entities regulated by RBI, SEBI, IRDAI and PFRDA to their existing customers and by government entities for government to citizen communication."
> "TRAI has mandated use of 140xx series numbers for making promotional calls by entities of any sector. Entities desirous of availing 140 series number for making promotional calls must register with Telecom Service Providers under the TCCCPR framework and comply with the provisions of the regulation."

*1600 series.* DoT letter No. 16-2/2023-AS-III/TRAI/154 (the last three digits are handwritten in the scan) of 23.12.2024 allots `1600ABCXXX` to "Government (Centre/State) and Regulators, Financial Entities Regulated by RBI, SEBI, PFRDA, IRDA etc." (Note: "If any other type of entity requires assignment of number resources under this series, the same may be intimated by TRAI.") It modified an earlier DoT office memorandum of 28.05.2024 that had split Government (1600) and Financial Entities (1601). TRAI Direction of 19.11.2025 records that DoT allocated 1600 "exclusively for Government (Central/State) entities and BFSI (Banking, Financial Services, and Insurance) sector entities", and sets mandatory phased adoption with these end dates: commercial banks 1 January 2026; large NBFCs, payments banks, small finance banks 1 February 2026; remaining NBFCs, co-operative banks, RRBs 1 March 2026; mutual funds and AMCs 15 February 2026; qualified stockbrokers 15 March 2026; other SEBI intermediaries voluntary "for time being"; PFRDA CRAs and PFM-PoPs 15 February 2026. TRAI Direction of 16.12.2025 extends this to IRDAI entities with 15 February 2026. After those dates such entities "shall not be permitted to initiate any service or transactional voice calls, even with the explicit or inferred consent of customers, from numbers other than those allocated under the 1600-series".

*1601 series.* DoT letter No. 16-2/2023-AS-III/TRAI/N115 of 30.6.2026 approves "separate numbering series 1601 exclusively for service and transactional voice calls" for "Entities in sectors other than BFSI and Government sector", pattern `1601ABCXXX`, and requires the operator to "ensure adequate verification of each and every entity" and to obtain an undertaking of exclusive use, and "shall assign 10 digit numbers only".
TRAI Direction F.No. M-5/11/(1)/2022-QoS (E-6703) of 10 August 2026:
> "... implementation of the 1601 numbering series shall be carried out in a phased manner ..."
> "... during the Phase-I implementation, Access Providers shall allocate numbering resources from the 1601 numbering series only to the eligible entities belonging to the sectors specified in Annexure-I ..."
> Annexure-I: "Utilities: Electricity distribution companies, water utilities, city gas distribution companies, LPG distribution entities, and such other utility service providers. Logistics and courier services: Courier companies, express logistics companies, parcel delivery service providers, freight and logistics service providers engaged in delivery of consignments."
> "Under no circumstances shall such numbering resources be used for Promotional Voice Calls."
> "... additional sectors/entities eligible for allocation of the 1601 numbering series shall be notified separately by the Authority from time to time."
The Direction requires Access Providers to finish onboarding Phase-I entities within 90 days of 10 August 2026, which is 8 November 2026, today. DoT allocated 1601 blocks to operators on 1 September 2026 (for example Reliance Jio, `1601-200-XXX` to `1601-221-XXX`).

The Third Amendment EM states the position directly (para 8.B, p. 35): "As of now, the Authority has designated 140xx for promotional communications, 1600xx series for Government communications, and for service and transactional calls by BFSI sector entities; and 1601xx series for service and transactional calls by Utilities, Logistics and Courier companies." EM para 6.B.ii (p. 30): TRAI considered extending 1600 to other sectors and concluded "it is not desirable to extend 1600 series to other sectors, and instead separate series may be issued for them".

*Eligibility answer.* A clinic, coaching institute or D2C brand is not in Phase I and is not BFSI or Government. A hospital or clinic is not a "utility". A D2C brand is not a "courier or logistics company", even though it ships goods. So, as of today, **none of the three can be allocated a 1600 or 1601 number**, and 140 is open to all sectors for promotional calls only.

*Service calls from other numbers.* TRAI's EM records that "a large number of service and transaction calls are also made by the Senders using normal 10 digit numbers" (EM para 8.B.xii, p. 35). Regulation 3(1) nevertheless says every Access Provider "shall ensure that any commercial communication using its network takes place only using registered headers or the number resources allotted to the Senders from special series assigned for the purpose of commercial communication". Whether a clinic's or D2C brand's genuine service call (not promotional) from an ordinary number is compliant, pending extension of the 1601 series, is not answered by any text I read. EM para 5.D.xiii rejected a request to exempt declared non-series numbers, saying "designating special series for commercial communications would be the appropriate approach".

**Source URL and date checked.**
- TRAI PR 91/2026: https://www.trai.gov.in/sites/default/files/2026-07/PR_No91of2026.pdf (checked 2026-11-08)
- DoT 1600 letter of 23.12.2024 (and appended OM of 28.05.2024): https://www.dot.gov.in/static/uploads/2025/07/7b8abd2429f21e93d64e636ce89b2352.pdf (scan read visually, checked 2026-11-08)
- TRAI Direction 19.11.2025: https://www.trai.gov.in/sites/default/files/2025-11/Direction_19112025.pdf
- TRAI Direction 16.12.2025 (IRDAI): https://www.trai.gov.in/sites/default/files/2025-12/Direction_16122025.pdf
- DoT 1601 letter 30.6.2026: https://www.dot.gov.in/static/uploads/2026/06/8ff32b52c48ddcf909ac8c18f02abb22.pdf
- TRAI Direction 10.08.2026: https://www.trai.gov.in/sites/default/files/2026-08/Direction_10082026.pdf
- DoT 1601 allocation to Jio 1.9.2026: https://www.dot.gov.in/static/uploads/2026/09/d961ed4c81c05992392ba005f4f31501.pdf
- Third Amendment EM (paragraphs cited) as listed above. All checked 2026-11-08.

**Verdict.** Doc 06:10 (140 for promotional): `CONFIRMED`. Doc 06:11 "Commercial Enterprises" for 1600/1601: `REFUTED`. 1600 is Government and BFSI only. 1601 is open only to Utilities and Logistics/Courier today. Doc 06:11 "Mandatory" for 1600: `CONFIRMED` only for the RBI, SEBI (MFs/AMCs and QSBs), PFRDA and IRDAI entities in the Directions, with the phase dates above, and for government-to-citizen communications per TRAI PR 91/2026; other entities are not required to use it, and for BFSI entities the mandate concerns calls to their existing customers.

**Impact on the specs.** Doc 06 §1 and §2's 1600/1601 router, Doc 01:62, 01:65, Doc 09:64-66, 09:75-77, 09:104 and Doc 10:168 ('TRAI_1601_TRANSACTIONAL') assume every service call can use 1601. Surface A and B launch customers cannot. The series choice has to be per tenant sector, and the Compliance Gate needs a "no eligible series" outcome for service calls, routed either to a declared ordinary number if a lawyer confirms it, or to blocked. FR-13's missed-call bridge (Q6) is built around 1601 misses, so its trigger must be generalised. Plivo's ability to provide 1600 or 1601 numbers is for P0-V4.

**Proposed ruling (needs Founder for the product consequence).** "Doc 06:11 is replaced. 140xx is used for promotional calls and is open to all tenants that register under TCCCPR. 1600xx is available only to BFSI tenants (RBI, SEBI, IRDAI, PFRDA regulated) and Government; 1601xx only to tenants in sectors TRAI has opened (today Utilities and Logistics/Courier). Eligibility is a tenant-level attribute with sector and evidence, checked by the Compliance Gate. Other tenants' service calls are routed as declared A2P calls from ordinary numbers only after a lawyer confirms this complies with regulation 3(1); until then the Gate blocks them and the product uses inbound-first and WhatsApp for those tenants."

### Q3. Calling hours, DND and preference checks, consent, DLT for voice, how an AI platform fits (Doc 06:10, 06:38, 06:98, 06:37)

**Claim or question.** Doc 06:10 says promotional calls "strictly restricted to 9:00 AM – 9:00 PM IST". Doc 06:35-37 queues out-of-window calls for "next morning 09:05 AM IST". Doc 06:38 and 06:98 assume DLT DND scrubbing and a `dl_template_id`. What does "DLT" require for voice, and how does an AI platform fit (principal entity, telemarketer)?

**What the official source says.**

*Calling window.* TCCCPR 2018, Schedule-II, item 3, lists nine time bands for commercial communications: (i) 00:00-06:00, (ii) 06:00-08:00, (iii) 08:00-10:00, (iv) 10:00-12:00, (v) 12:00-14:00, (vi) 14:00-16:00, (vii) 16:00-18:00, (viii) 18:00-21:00, (ix) 21:00-24:00. Note-1 (TCCCPR 2018 PDF p. 32): "Time Bands (i), (ii), (iii) and (ix) shall be default OFF for all customers irrespective of the status of registration of customer i.e. for all customers including those who have not registered any type of preference(s), anytime unless customer has registered its preference(s) and switched ON". So 08:00 to 10:00 and 21:00 to 24:00 are off by default. The default window for promotional communications is **10:00 to 21:00**, and a customer may opt into the other bands. The Third Amendment changed only the notes that apply to transactional and service messages ("transactional type and service type of Commercial Communications shall not be blocked during any time band", p. 15), and EM para 22.B.ii (p. 56) confirms "No time restrictions have been included for delivery of these types of communications". The Second and Third Amendments do not change the default bands for promotional communications (checked by searching both). The RBI NBFC Directions restrict recovery-call hours separately, which is out of scope here.

*DND and preferences.* TRAI PR 91/2026: "A customer who has blocked any or all sectors from receiving promotional calls on the DND registry will not receive any calls from 140 series originating from entities of the blocked sectors." Schedule II (as amended by the Third Amendment, pp. 13-14) has the categories Banking/Insurance/Financial products, credit cards; Real Estate; Education; Health; Consumer goods and automobiles; Communication/Broadcasting/Entertainment/IT; Tourism and Leisure; Food and Beverages, plus `BLOCK PROMO` (all promotional). So a clinic's promotional calls fall under Health, a coaching institute's under Education, a D2C brand's under Consumer goods. Scrubbing is done on the DLT platform by the Access Provider or its delegated Scrubber, not by the sender: the EM says "promotional calls made using 140 series numbers are scrubbed at preference registry" (EM para 13.B.i, p. 42), and the definition of `Scrubbing` is a registered entity's function under the regulations.

*Consent.* The Third Amendment defines (Regulation 2(k)) "Consent" as voluntary permission, explicit or inferred, and adds Explanation 1 limiting it to "establishment of communication channel" and Explanation 3 that nothing here exempts a Sender from the DPDP Act. Regulation 2(y) "Explicit Consent" means consent "verified directly from the Recipient in a robust and verifiable manner and recorded by Consent Registrar; or; obtained by the Sender through any verifiable means prior to or outside the Consent Registration Function framework, and subsequently registered in the Consent Register". Promotional calls with explicit digital consent may be delivered irrespective of DND preferences (Second Amendment, Regulation 2(av) Explanation). Regulation 2(bb) "Relationship" (inferred consent) now means: (i) a prior or existing business relationship; (ii) an inquiry within the preceding 7 days, "made in writing or through digital means, and ... maintained in a verifiable form by the Sender"; (iii) an application within the preceding 3 months. EM paras 4.2.B.iii and 4.2.B.vii (pp. 23-24) explain the limits. Regulation 2(bh) defines Service Call: (i) to the Sender's customer for delivery, warranty, safety, balance alerts and so on, not requiring explicit consent; or (ii) to facilitate a commercial transaction "after obtaining Explicit Consent ... valid for a period of seven days or until revoked ... whichever is earlier" and renewable by the customer for seven days at a time. Regulation 2(bt) (Second Amendment) Transactional is limited to within 30 minutes of a customer-initiated transaction. Mixing promotional content into a service call makes it promotional ("Provided that if promotional content is mixed with any type of commercial Voice Call, such voice call shall be treated as a Promotional Voice Call", Second Amendment, Regulation 2(av) proviso).

*What DLT requires for voice, and `dl_template_id`.* The 2018 definitions of "Content Template for Transaction" and "Content Template for Promotion" include voice calls, and the 2018 EM said "Templates may also be registered for voice calls in form of scripts and transcripts" and "Content of commercial communications via transactional voice calls are also required to be registered as a template of transcript of voice content" (TCCCPR 2018 PDF pp. 71-72). However, the Second Amendment EM (para 51-52, pp. 33) records the stakeholder position that real-time scrubbing of voice content "is not practical" and concludes "there does not seem to be a need presently for any separate regulation", requiring only pre-declaration. I found no text requiring a template identifier per voice call. Voice calls are controlled at the level of number series (140/1600/1601) and the CLI (Schedule-I item 2: headers include "Calling Line Identity for Senders making Promotional Voice Calls, Transactional Voice Calls and Service Voice Calls from 140-level numbering series or any other numbering series directed by the Authority/DoT"). A dynamic AI conversation cannot be a fixed template anyway. Whether a specific operator's DLT portal asks for a voice template at 140-series registration is `UNVERIFIABLE`: the operator portals are JavaScript applications that could not be read (see Q13).

*How an AI platform fits.* TCCCPR 2018 Regulation 2(bf) "Sender" includes "The person who sent the message or made a voice call, caused the message to be sent or the voice call to be made or authorized the sending of the message or making of the voice call", and the entity whose goods or services are promoted. "Telemarketer" means "a person or legal entity engaged in the activity of transmission or delivery of commercial communication or scrubbing or aggregation". EM para 26.B.i (p. 58) on Cloud Communication Platforms: "under the regulatory framework, the Registered Cloud Communication Platforms (RCCPs) act as Senders/aggregators ... it is the RCCP who make outgoing calls to the recipient as well as to the Sender using it's own telecom resources, and then bridges them ... Under these circumstances, the RCCP cannot be treated at par with an Access Provider, and accordingly must meet the obligations as a Sender/aggregator." EM para 5.D.vi (pp. 27-28): "in case the CLIs owned by an intermediary are used by a PE for sending UCC, the intermediary must ensure that such CLIs are not misused for UCC, otherwise, action under the regulation will be taken by the Access Providers against the telecom resources of the intermediary, without prejudice to any other regulatory action that may be taken against the PE." The Explanation to Regulation 25 (as substituted, p. 10): "Sender shall mean a Sender or Telemarketer, who has been allotted the telecom resource by the Access Provider, that has been used for making such communication". Second Amendment Regulation 22(1)(e)(i): "there shall not be more than two Telemarketers i.e. one Telemarketer with Aggregator Function and one Telemarketer with Delivery Function, or as directed by the Authority from time to time".

Reading these together (engineering reading): each tenant is the Principal Entity (PE) and the Sender for its calls and must be registered as such with an Access Provider. Arohha will be at minimum a Telemarketer with aggregator function, and if it holds the numbers it is "the Sender" under the Regulation 25 Explanation as far as those numbers are concerned. Which of these Arohha must register as is a lawyer question.

**Verdict.** Doc 06:10's 9:00 start: `REFUTED`. The default window is 10:00 to 21:00 and the 09:00-10:00 slot is default OFF unless the customer has switched it ON. Doc 06:38's DND gate: `CONFIRMED` that promotional calls are checked against preferences on 140-series, but Doc 06:38 wrongly implies Arohha can query a DND registry itself; `UNVERIFIABLE` whether an aggregator can obtain direct DND data. `dl_template_id` for voice: not required per call by any text I read, so the field should not be mandatory; `UNVERIFIABLE` whether an operator demands it at registration.

**Impact on the specs.** Doc 06:35-37's window and 09:05 queue time must change to 10:00 and 10:05. Doc 06:98 `dl_template_id` should be optional and semantically a template or CLI declaration reference, not assumed present. `trai_series_used` needs additional values (1600, a declared non-series number). The Gate must store the 7-day inquiry evidence, the explicit-consent expiry for category (ii) service calls, and a per-tenant preference category. Doc 01:60-62 Speed-to-Lead, see Q4.

**Proposed ruling.** "Doc 06:10, 06:35-37: the promotional window is 10:00 to 21:00 IST by default (TCCCPR Schedule-II item 3, Note-1), with a per-recipient extension only if the customer has registered a preference for the other bands. Doc 06:98: `dl_template_id` is optional and not per call. The Gate stores: inquiry evidence (timestamp, digital source) with the 7-day expiry; application evidence with the 3-month expiry; explicit-consent reference and expiry for Regulation 2(bh)(ii) service calls; the tenant's TCCCPR preference category."

### Q4. Pre-recorded, auto-dialled and AI voice calls; playbooks in Doc 01:60-68

**Claim or question.** Any prior-approval or disclosure rule for AI calls that applies to the Doc 01:60-68 playbooks (Speed-to-Lead, COD verification, healthcare appointment reminders).

**What the official source says.**

Third Amendment Regulation 2(ea) (p. 1): "'Application-to-Person call or A2P call' refers to a voice call that is initiated by an application, software system, or automated platform without direct human dialling and delivered to an individual telecom subscriber; including using autodialling, robo-calls and/ or pre-recorded/ artificial voice technologies". TCCCPR 2018 Regulation 2(bc) defines "Robo Calls" as calls using "an artificial or prerecorded voice to interactively deliver a voice message without the involvement of human being on calling side for participating in the dialogue".

Third Amendment Regulation 4 (substituted, p. 3):
> "4. Intimation regarding use of A2P calls. Every Sender shall declare to the Originating Access Provider (OAP), in advance, about the use of Application-to-Person (A2P) calls, along with the details such as Calling Line Identification (CLI) ranges to be used for making A2P calls, or any other details as specified by the Authority from time to time, and such declaration shall be recorded on the DLT platform by the OAP along with the levels/series/numbering resources assigned to such Sender:
> Provided that any such call made by a Sender without prior declaration to the OAP, shall be treated as Unsolicited commercial communication, and the OAP shall take action against such Sender as per the provisions of these regulations."

EM para 5.D (pp. 27-29) explains that TRAI could not distinguish live-agent bridges from automated calls and decided "the regulations apply to all A2P calls", and that the termination charge (Regulation 35A, up to 5 paise per minute) does not apply to the designated series. The Fourth Amendment defers Regulation 35A to a date TRAI will notify. Commencement of Regulation 4: "regulation 4, regulation 6, regulation 8(a) and regulation 18 ... shall come into force after sixty days" of Gazette publication (p. 1). The notification is dated 18 September 2026; the TRAI PDF does not show the Gazette date. If published that day, Regulation 4 commences on or about 17 November 2026.

*Disclosure.* I found no TRAI, DoT or DPDP text that requires a caller to be told that the voice is AI. The Second Amendment EM para 49 records only a stakeholder suggestion that robo-calls begin with an option to refuse, and it was not adopted. MeitY's FAQ on the IT Rules 2026 synthetic-information amendments addresses labelling of synthetic audio by intermediaries that publish content, not telephone calls by a business; it is not a call-disclosure rule. Telecom Act 2023 section 28 gives the Government power to make rules on specified messages (promotional messages), and TCCCPR is made under the TRAI Act. No rule requiring AI disclosure on calls was found.

*Playbook classification (engineering reading).*
| Playbook | Likely category | Series and condition |
| :--- | :--- | :--- |
| Doc 01:61-62 Speed-to-Lead (real estate, EdTech, clinics) | Promotional if the content solicits business, which "qualifies budget/timeline" and "books a site visit" does. An inquiry within 7 days gives a Relationship and therefore inferred consent, if the inquiry was in writing or digital and is kept verifiably. | 140-series, 10:00 to 21:00 by default, subject to preference scrub, unless explicit consent is registered. Not 1601. |
| Doc 01:64-65 COD verification | Service Call to the Sender's customer, if purely about delivery of an existing order and not promotional | The D2C brand cannot get 1601. See the Q2 issue. |
| Doc 01:67-68 Healthcare reminder | Service Call ("information regarding delivery of goods or services") if not promotional | The clinic cannot get 1601. See the Q2 issue. |

**Source URL and date checked.** Third and Fourth Amendments as listed above; Second Amendment EM as listed above; IT Rules FAQ https://www.meity.gov.in/static/uploads/2025/10/065b6deb585441b5ccdf8be42502a49c.pdf (read by excerpt). Checked 2026-11-08.

**Verdict.** "Prior declaration of AI and auto-dialled calls": `CHANGED`, now mandatory in Regulation 4 (in force about 17 November 2026, subject to the Gazette date). "Prior approval of content": not required (declaration only). "AI disclosure on calls": no rule found. Doc 06:78-81's disclosure is a sound product policy, not a TRAI or DPDP requirement.

**Impact on the specs.** Every outbound call flow needs an A2P declaration record for the CLI or series before the first call, and the Gate must block a call whose CLI is not declared (an undeclared call is UCC by definition). The live call lab (Doc 09 Mode C) also places A2P calls. Lead capture must store a verifiable digital inquiry record with a 7-day expiry. Doc 06:40-50's runtime guardrail remains essential because a promotional sentence on a service call turns the whole call promotional.

**Proposed ruling.** "Compliance Gate gains a hard check: no outbound dial unless the CLI or series has an A2P declaration reference recorded for that tenant. Doc 01:62, 01:65, 01:68: series is chosen by Gate from tenant eligibility and call category, not hard-coded 1601. Speed-to-Lead is treated as promotional unless a lawyer rules otherwise. The AI disclosure stays as a founder-level product policy."

### Q5. Fines of ₹2 lakh to ₹10 lakh (Doc 06:9)

**Claim or question.** Doc 06:9: wrong headers or 10-digit numbers trigger "immediate SIP trunk disconnection and fines of ₹2 Lakh to ₹10 Lakh". Who pays, and what happens to senders?

**What the official source says.**

Second Amendment, Regulation 27(1)(d) and 28(1)(d) (pp. 10-11): if an Access Provider misreports complaint counts it is "liable to pay, by way of financial disincentive, an amount of two lakhs rupees", and for repeated misreporting "five lakhs rupees for the second consecutive misreporting and ten lakhs rupees for each consecutive misreporting occurring thereafter". Regulation 28A: total financial disincentives "shall not exceed fifty lakhs rupees per calendar month per LSA". These fall on Access Providers. EM para 15 of the Third Amendment (p. 45) restates that "FD is imposed on the Access Providers".

Consequences for senders, Regulation 25 as substituted by the Third Amendment (pp. 7-10). The regulation separates complaints about registered senders and telemarketers from complaints about unregistered ones:

- *Unregistered senders and telemarketers (Regulation 25(5)-(6)).* If "there are three or more complaints against the Sender from unique Recipients during the last ten days across all Access Providers, and also any CLI allotted to the Sender has been identified or maintained as 'Suspected high probability UCC CLI' ... or, if there are five or more complaints ... the OAP shall immediately suspend the outgoing services of the telecom resources of the Sender which were utilized for sending UCC", and then investigate. On confirmation: "for the first instance of violation, outgoing services of all telecom resources including PRI/SIP trunks, SIMs etc. allotted to the Sender shall be barred by all the Access Providers for a period of fifteen days, irrespective of whether those telecom resources were actually used or not in making such communications"; for subsequent violations, "all telecom resources ... shall be disconnected by all the Access Providers for one year", the Sender is blacklisted, and the devices used are blocked for one year. Regulation 3(2) applies this logic to any sender not registered: "all the telecom resources of such Sender may be put under suspension or may also be disconnected".
- *Registered senders and telemarketers (Regulation 25(4)).* The OAP checks whether regulatory pre-checks were carried out and, on non-compliance, takes "action against the defaulting entity as provided for in these regulations and Codes of Practice". Promotional calls made from series assigned for service and transactional calls: "the action shall be taken by the Access Provider as directed by the Authority from time to time" (Regulation 25(4)(f); EM para 13.B.viii records that the earlier text allowed suspension, barring, disconnection and blacklisting, and that TRAI will now direct graded action). Regulation 22(1)(g) (Second Amendment) lets the Access Provider "impose financial disincentives on registered Senders and Telemarketers or forfeit their security deposit, and also suspend or blacklist them".
- *AI detection (Regulation 21A).* Operators' AI-based detection can trigger KYC re-verification and, on repeat, barring.
- *Scope.* EM para 13.B.vi (p. 42): "under the regulations, the action has to be taken against all the telecom resources of the UCC Sender across all the TSPs ... whole PRI/SIP links need to be barred, and not individual DID numbers". The Regulation 25 Explanation (p. 10) treats the entity allotted the telecom resource as the Sender for this purpose.
- *Restoration (Regulation 29, p. 11).* "on payment of a restoration charge of rupees five thousand per resource", capped at "rupees five lakh", where "in the case of PRI or SIP trunks, each DID number shall be treated as a separate telecom resource".

Telecom Act 2023, Third Schedule, item 3 (contravention of section 28, protection of users): civil penalty up to ₹50,000 for a first offence and up to ₹2 lakh for each subsequent instance, or suspension of telecommunication service, or both. Section 28 has been in force since 26 June 2024 (Notification No. 2408(E) of 21 June 2024, per the PIB release).

**Source URL and date checked.** Second and Third Amendments as listed above; Telecom Act 2023: https://www.dot.gov.in/static/uploads/2025/07/f9cded65465151e5743f10ec386f3ad9.pdf; PIB: https://www.pib.gov.in/PressReleasePage.aspx?PRID=2031057&reg=3&lang=2. Checked 2026-11-08.

**Verdict.** `REFUTED` as stated. The ₹2 to ₹10 lakh are financial disincentives on Access Providers for misreporting. Senders face barring, disconnection, blacklisting, restoration charges and operator-imposed amounts. "Immediate suspension" is real once the complaint threshold is met, and "immediate disconnection" is not. Telecom Act civil penalties for section 28 contraventions are real amounts but depend on the rules made under section 28, and I did not find such rules.

**Impact on the specs.** Doc 06:9 misleads the threat model. The bigger risk is multi-tenant: **if Arohha holds the SIP trunks or numbers and a tenant triggers the Regulation 25(5) threshold (ordinary-number service calls that draw complaints would be handled that way), every tenant on those resources can be barred for 15 days, and a repeat event disconnects all resources for a year**, per the Regulation 25 Explanation and EM paras 5.D.vi and 13.B.vi. A single shared trunk across tenants is a platform-level single point of failure.

**Proposed ruling.** "Doc 06:9 replaced with the actual consequences for senders. Architecture must treat complaint-driven barring as a platform failure mode: per-tenant isolation of numbering and, where possible, of trunks, with a per-tenant kill switch in the Gate, complaint monitoring per CLI, and a documented response plan for a 15-day bar." The cost and feasibility of per-tenant trunks are questions for P0-V4 and the Founder.

### Q6. Can customers call back 160-series numbers? (Doc 06:58)

**Claim or question.** Doc 06:58: "telecom networks block customers from dialing back 160-series numbers directly (or route them to generic IVRs)". Doc 06:67 tells customers "1601 service lines cannot receive direct return calls".

**What the official source says.** Nothing official that I could find. DoT's letters of 23.12.2024 and 30.6.2026, TRAI's Directions of 19.11.2025 and 10.8.2026 and the Regulations do not say whether 1600 or 1601 numbers accept inbound or return calls. They say only "10 digit numbers", "service and transactional voice calls" and per-operator allocation. Searches of the Second and Third Amendment text for "call back", "incoming" and "return call" found nothing on this. Vendor pages (not official, labelled as such): Exotel writes "1600 numbers are for outbound service calls from banks, insurers, and government bodies" (https://exotel.com/blog/1600-phone-number/); Tata Tele Business describes only outbound use (https://www.tatatelebusiness.com/marketing-solutions/1600-phone-number-series/). Neither states that return calls are blocked. DoT's letters also show the actual number format is `1601ABCXXX` (10 digits).

**Source URL and date checked.** DoT and TRAI documents as cited under Q2; vendor pages as cited above. Checked 2026-11-08.

**Verdict.** `UNVERIFIABLE`. No official text says this. It may be true in operator practice, but a claim made to customers must not rest on memory or vendor marketing.

**Impact on the specs.** The missed-call bridge logic (FR-13) is not invalidated, because a missed outbound call is worth following up regardless. Doc 06:67's customer-facing note must not be sent until verified, and the Doc 06:58 "bottleneck" rationale must not be repeated as fact. Since launch customers cannot get 1601 at all (Q2), the bridge trigger should apply to any eligible outbound service call, not 1601 only. Doc 06:67 also asserts a telecom fact to end customers, which is a misleading-communication risk.

**Proposed ruling.** "Doc 06:58 and 06:67: delete the statement that 160-series numbers cannot be called back until a real test on an allocated number confirms the behaviour per operator. FR-13's bridge trigger is 'an eligible outbound service call ended unanswered', not '1600/1601 only'."

---

## DPDP

Sources, all checked 2026-11-08:
- Act: https://www.meity.gov.in/static/uploads/2024/06/2bf1f0e9f04e6fb4f8fef35e82c42aa5.pdf
- Rules G.S.R. 846(E): https://www.meity.gov.in/static/uploads/2025/11/53450e6e5dc0bfa85ebd78686cadad39.pdf
- Commencement G.S.R. 843(E): https://www.meity.gov.in/static/uploads/2025/11/c56ceae6c383460ca69577428d36828b.pdf
- Board establishment G.S.R. 844(E): https://www.meity.gov.in/static/uploads/2025/11/50996183a26caa9f70c4c13ea3a562c2.pdf
- Corrigendum G.S.R. 892(E) of 10.12.2025: https://www.meity.gov.in/static/uploads/2025/12/3c7ebbae0e5456f493f486e6845df86b.pdf
- Removal of Difficulties Order, S.O. 5458(E) of 5.10.2026: https://www.meity.gov.in/static/uploads/2026/10/daf495a7b5798a3dfa72a944b51fc176.pdf
- MeitY call for Board appointments, 6.5.2026: https://www.meity.gov.in/static/uploads/2026/05/cd481c027470b420b4cb85fb40a91c53.pdf

### Q7. "DPDP Act 2026"; the Rules; commencement dates (Doc 06:3 and title)

**Claim or question.** Doc 06 title and 06:3 refer to a "DPDP Act 2026" and "Consent Manager Framework effective Nov 13, 2026". Is there such an Act? When do the main obligations start?

**What the official source says.** The Act is "THE DIGITAL PERSONAL DATA PROTECTION ACT, 2023 (NO. 22 OF 2023)", assented 11 August 2023. The only 2026 instrument is the Digital Personal Data Protection (Removal of Difficulties) Order, 2026 (S.O. 5458(E), 5 October 2026, published 6 October 2026), which makes two textual fixes to sections 9(1) and 10(2)(c)(ii) and does not change timelines.

G.S.R. 843(E) of 13 November 2025 (Gazette No. 757, masthead "NEW DELHI, THURSDAY, NOVEMBER 13, 2025"):
> "(a) the date of publication of this notification in the Official Gazette as the date on which the provisions of sub-section (2) of section 1, section 2, sections 18 to 26 sections 35, 38, 39, 40, 41, 42, 43, and sub-sections (1) and (3) of section 44 of the said Act shall come into force;
> (b) one year from the date of publication of this gazette on which the provisions of sub-section (9) of section 6 and clause (d) of sub-section (1) of section 27 of the said Act shall come into force.
> (c) eighteen months from the date of publication of this gazette, on which the provision of sections 3 to 5, sub-sections (1) to (8) and (10) of section 6, sections 7 to 10, sections 11 to 17, section 27 except clause (d) of sub-section (1) of the said section, sections 28 to 34, 36, 37 and sub-section (2) of section 44 of the said Act shall come into force."

G.S.R. 846(E) (the Rules), Rule 1: "(2) Rules 1, 2 and 17 to 21 shall come into force on the date of their publication in the Official Gazette. (3) Rule 4 shall come into force one year after the date of publication of this Gazette. (4) Rules 3, 5 to 16, 22 and 23 shall come into force eighteen months after the date of publication of this Gazette." The Corrigendum G.S.R. 892(E) reads "in the Official Gazette" for "of this Gazette" in those lines.

Rule 4 is "Registration and obligations of Consent Manager"; section 6(9) requires Consent Managers to register with the Board, and section 27(1)(d) is the Board's power on Consent Manager breaches. So 13 November 2026 is the date for the **Consent Manager framework only**.

Date precision. The Gazette masthead says November 13, 2025, but the Gazette's digital signature is dated 14 November 2025 and the e-Gazette ID contains 14112025, and the PIB release says the Rules were "notified ... on 14 November 2025". So the one-year date is 13 or 14 November 2026 and the eighteen-month date is 13 or 14 May 2027. Plan for the earlier date; a lawyer can confirm the exact day.

The Board was established by G.S.R. 844(E) with effect from publication. On 6 May 2026, MeitY invited applications for Chairperson and Members, so the appointments were still in progress then; whether it now has members is `UNVERIFIABLE` from what I could read. Section 44(2) of the Act omits section 43A of the IT Act and commences only at 18 months, so until then section 43A and the SPDI Rules 2011 (G.S.R. 313(E) of 11 April 2011) continue to apply. Those Rules' Rule 5(1) requires written consent before collecting sensitive personal data, which includes medical records and financial information under Rule 3 (read from a search excerpt of the India Code copy, https://www.indiacode.nic.in/ViewFileUploaded?path=AC_CEN_45_76_00001_200021_1517807324077%2Frulesindividualfile%2F&file=GSR313E_10511%281%29_0.pdf, because direct download timed out; exact wording needs checking).

Any change of the 18-month timeline: MeitY consulted in January 2026 on shortening it (news reports only). I found no notification changing the dates, and MeitY's site search shows only the Removal of Difficulties Order, so `UNVERIFIABLE` as of today whether a change is pending. Last checked 2026-11-08 against MeitY's public document listing.

**Verdict.** "DPDP Act 2026": `REFUTED`. "Consent Manager Framework effective Nov 13, 2026": `CONFIRMED` for Rule 4 and sections 6(9) and 27(1)(d), subject to the 13/14 November ambiguity. The main obligations start 18 months after publication (`CHANGED` relative to any reading that they start in November 2026), on 13 or 14 May 2027.

**Impact on the specs.** Doc 06 title, 06:3, 06:75, Doc 10:294 and Doc 13's references to "DPDP 2026" are wrong labels. The compliance timeline for launch: the Consent Manager date does not create a duty for Arohha unless it becomes a Consent Manager. The main DPDP duties apply from May 2027, and SPDI Rules apply until then. A launch before May 2027 is under the SPDI Rules, which is different from Doc 06's framing.

**Proposed ruling.** "All documents: use 'DPDP Act, 2023' and 'DPDP Rules, 2025'. Consent Manager framework commences 13/14 November 2026, and the Act's main obligations commence 13/14 May 2027. The SPDI Rules 2011 apply until then. Engineering builds to the DPDP Act and Rules standard from the start, since they will apply within months of launch."

### Q8. Localisation, AI disclosure, notice, consent, legitimate uses, erasure, retention, breach, children, cross-border (Doc 06:12)

**Claim or question.** Doc 06:12 says DPDP "requires verifiable, itemized consent records, clear disclosure when processing personal data via automated systems, data localization in India, and right-to-erasure workflows". What does the text actually say?

**What the official source says.**

| Topic | Text | Reading |
| :--- | :--- | :--- |
| Localisation | Section 16(1): the Government "may, by notification, restrict the transfer of personal data by a Data Fiduciary for processing to such country or territory outside India as may be so notified." Rule 15: data "may be transferred outside the territory of India subject to the restriction that the Data Fiduciary shall meet such requirements as the Central Government may ... specify in respect of making such personal data available to any foreign State ...". Rule 13(4): a Significant Data Fiduciary must ensure specified data "is not transferred outside the territory of India". | No general localisation duty. Possible for Significant Data Fiduciaries only if they are notified and data is specified. Section 16(2) preserves stricter sectoral laws. |
| AI or automated disclosure | Nothing in the Act or Rules requires disclosing use of automated systems or AI. Section 2(x) defines processing as "wholly or partly automated". Section 5 and Rule 3 require a notice (below). Rule 13(3) makes Significant Data Fiduciaries verify "algorithmic software" for risks. | No AI-disclosure duty. |
| Notice | Section 5(1): a consent request must be accompanied or preceded by a notice of "the personal data and the purpose", the manner of exercising rights, and the manner of complaining to the Board. Rule 3: the notice must be "understandable independently of any other information", in "clear and plain language", with "an itemised description of such personal data" and "the specified purpose or purposes of, and specific description of the goods or services", and a link for withdrawing consent and exercising rights. | "Itemised" applies to the notice, under Rule 3. Language: section 5(3) and 6(3) require English or an Eighth Schedule language on option. |
| Consent | Section 6(1): "free, specific, informed, unconditional and unambiguous with a clear affirmative action". Section 6(10): "the Data Fiduciary shall be obliged to prove that a notice was given by her to the Data Principal and consent was given". Section 6(4): withdrawal "with the ease of doing so being comparable to the ease with which such consent was given". | Burden of proof is the real basis for a consent record. |
| Legitimate uses | Section 7(a): "for the specified purpose for which the Data Principal has voluntarily provided her personal data to the Data Fiduciary, and in respect of which she has not indicated to the Data Fiduciary that she does not consent to the use of her personal data." | Likely basis for an inbound caller's request (see Q9). |
| Erasure | Section 12(3): on request "the Data Fiduciary shall erase her personal data unless retention of the same is necessary for the specified purpose or for compliance with any law". Section 12(1) limits the right to data given by consent "including consent as referred to in clause (a) of section 7". Section 8(7): erase upon withdrawal or when "it is reasonable to assume that the specified purpose is no longer being served", unless retention "is necessary for compliance with any law". | Retention must be purpose-bound and time-limited. |
| Retention | Section 8(7), Rule 8. Rule 8(3): "a Data Fiduciary shall retain, in respect of any processing of personal data undertaken by it or on its behalf by a Data Processor, such personal data, associated traffic data and other logs of the processing for a minimum period of one year from the date of such processing ... after which the Data Fiduciary shall cause such personal data and logs to be erased, unless further retention is required for compliance with any other law". Rule 6(1)(e): logs and personal data retained for a year to detect unauthorised access. Third Schedule applies to large e-commerce, gaming and social media only. | One-year floor, erase after, unless another law requires longer. In force from May 2027. |
| Breach notification | Section 8(6). Rule 7: "to each affected Data Principal ... without delay" and "to the Board" without delay plus detailed information "within seventy-two hours". | Doc 06 does not mention breach notification. Must be added. |
| Children | Section 2(f): child is under 18. Section 9(1): "verifiable consent of the parent" before processing a child's data. Section 9(3): no "tracking or behavioural monitoring of children or targeted advertising directed at children". Rule 10 verification. Fourth Schedule Part A: exemption for "a clinical establishment, mental health establishment or healthcare professional" where "Processing is restricted to provision of health services to the child ... to the extent necessary", and for an "educational institution" restricted to "tracking and behavioural monitoring" for educational activities or safety. | Clinics have a limited exemption. A coaching institute's AI that speaks with minors is a real issue, and the exemption is narrow. Lawyer. |
| Penalties | Schedule: up to ₹250 crore for security safeguard failures; up to ₹200 crore for breach notification and for children; up to ₹150 crore for Significant Data Fiduciary duties; up to ₹50 crore for others. | |

The Act also distinguishes Data Fiduciary and Data Processor (sections 2(i), 2(k), 8(1)-(2)). A clinic or D2C tenant is the Data Fiduciary for its callers. Arohha is a Data Processor for that processing, and must act under "a valid contract" (section 8(2)). For Arohha's own purposes (for example `FLAG_FOR_FINETUNE` in Doc 09:122, or using call slices for voice training), Arohha is a Data Fiduciary in its own right and needs its own legal basis.

**Source URL and date checked.** Act and Rules as listed above. Checked 2026-11-08.

**Verdict.** Doc 06:12 "data localization in India": `REFUTED` as a DPDP requirement. "Clear disclosure when processing personal data via automated systems": `REFUTED` as a DPDP requirement. "Verifiable, itemized consent records": partly right in substance (section 6(10) burden, Rule 3 itemised notice), wrong as phrased. "Right-to-erasure workflows": `CONFIRMED`.

**Impact on the specs.** FR-02 (India-only processing) is a stricter founder rule, not a DPDP duty, and stays. Doc 06:12 must not attribute it to DPDP. Add breach notification (72-hour Board report) and children's data handling. Doc 06 needs a Data Fiduciary and Data Processor role model, with a data processing agreement per tenant, and a separate basis for Arohha's own use of call data.

**Proposed ruling.** "Doc 06:12 replaced by: 'DPDP requires a lawful basis (consent or section 7 legitimate use), an itemised notice where consent is sought, proof of notice and consent on request (section 6(10)), erasure when the purpose ends unless another law requires retention, breach notification to the Board and affected people (Rule 7), parental consent for children unless exempted, and security safeguards. It does not require localisation or AI disclosure. FR-02 and the Honest AI Disclosure are founder product rules.' Arohha signs a Data Processing contract per tenant, and any use of call data for Arohha's own purposes needs its own consent basis."

### Q9. Seven-year retention, erasure interaction, cryptographic erasure, inbound consent (Docs 06:75, 06:105, 06:92-100)

**Claim or question.** Where does 7 years come from (Doc 06:75, 06:105)? Is it lawful alongside erasure? Is cryptographic erasure recognised officially? How does an inbound caller consent when a business's AI answers?

**What the official source says.**

*Where 7 years comes from.* The only "seven years" in the Act or Rules is in the DPDP Rules, First Schedule, Part B, item 4(c): "The Consent Manager ... shall maintain such record for at least seven years, or for such longer period as the Data Principal and Consent Manager may agree upon or as may be required by law." This is an obligation of a registered Consent Manager (a separate registered company type, net worth of at least ₹2 crore under Part A) regarding consents and notices on its platform. It is not an obligation of a Data Fiduciary or Data Processor. Doc 06's "7-Year Immutable Consent Ledger" appears to import that Consent Manager rule. Other candidate periods from the laws I checked are different lengths and cover different records: Companies Act section 128(5), books of account for eight financial years; Income Tax Department FAQ, books for 6 years from the end of the relevant assessment year; CGST Act section 36, 72 months (not verified from an official copy, listed as "not read"); the Medical Council Regulations 2002 regulation 1.3.1, medical records for three years (physicians, indoor patients). None of these is a basis for keeping a consent log for seven years.

*What the law requires.* Section 8(7) and Rule 8(3) (quoted in Q8): retain for one year, then erase unless another law requires more. Section 6(10) (burden to prove consent) is the real reason to keep consent evidence, and it has no stated period. For the erasure interaction, Rule 8(3) applies "without prejudice" and says logs must be kept a minimum of one year "from the date of such processing", and Case 1 of its illustration says the platform must retain records "even if X deletes her account". So an erasure request inside the first year does not by itself allow destroying the logs: section 12(3) permits retention "for compliance with any law", and Rule 8(3) is that law (from May 2027). This matters for the crypto-erasure design: destroying the key immediately would conflict with Rule 8(3) for data within the one-year floor unless a lawyer rules otherwise.

*Cryptographic erasure.* NIST SP 800-88 Rev. 2 defines cryptographic erase as "a purge sanitization technique in which key sanitization is applied to one or more keys ... making recovery of the decrypted target data infeasible" and treats it as a recognised purge method. The FAQ adds preconditions, including that no sensitive data was ever stored in plaintext and that keys be zeroized. Rule 6(1)(a) of the DPDP Rules lists "encryption, obfuscation, masking or the use of virtual tokens" as security safeguards. Neither the Act nor the Rules defines "erase" or says whether key destruction satisfies it. I found no Indian official statement either way. NIST is a US standard and not binding in India.

*Inbound callers.* There is no specific text. The available reading: section 7(a) covers data a person "has voluntarily provided ... for the specified purpose" (for example the caller's question and appointment request), and TRAI's EM para 2.B.vi (Third Amendment, p. 19) reads section 7(a) the same way for commercial communications. Section 2(za) defines "specified purpose" as the purpose in a notice, and section 7(a) does not itself require notice, so a caller who is told the purpose at the start is on firmer ground. Using that recording or transcript for anything else, such as fine-tuning or QA by Arohha's staff, is outside that "specified purpose" and would need consent. Section 6(1) requires "clear affirmative action", which a spoken "yes" could satisfy if it is captured and logged with the notice that preceded it (section 6(10) burden); whether a spoken consent on a phone line satisfies section 6 is a lawyer question.

**Source URL and date checked.**
- DPDP Rules and Act as listed above.
- NIST glossary: https://csrc.nist.gov/glossary/term/cryptographic_erase; NIST SP 800-88r2 FAQ: https://csrc.nist.gov/files/pubs/sp/800/88/r2/final/docs/sp800-88r2-faq.pdf (read by excerpt).
- Companies Act section 128(5), India Code: https://www.indiacode.nic.in/show-data?actid=AC_CEN_22_29_00008_201318_1517807327856&orderno=131 (read from official text through search excerpt; direct fetch returned 403).
- Income Tax Department FAQ: https://www.incometaxindia.gov.in/w/how-long-should-books-of-account-and-documents-be-kept-and-maintained- (read by excerpt).
- Medical Council Regulations: https://www.nmc.org.in/wp-content/uploads/2017/10/Ethics-Regulations-2002.pdf (read by excerpt).
All checked 2026-11-08.

**Verdict.** A 7-year retention requirement under DPDP for a Data Fiduciary or Data Processor: `REFUTED`. Cryptographic erasure recognised officially in India: `UNVERIFIABLE` (recognised by NIST, not addressed in the Indian texts I read). Inbound-caller consent mechanics: no specific rule; section 7(a) is the likely basis for the call's own purpose; `UNVERIFIABLE` beyond that without a lawyer.

**Impact on the specs.** Doc 06:105's `retention_expires_at DEFAULT NOW() + INTERVAL '7 years'` is unsupported, and retaining encrypted PII for 7 years may breach section 8(7). SC-040's erasure-by-key-destruction proposal is sound as a technical pattern but needs the one-year floor from Rule 8(3) built in. The `data_principal_phone_hash` (even as the keyed HMAC of SC-041) is still likely personal data under section 2(t) ("identifiable by or in relation to such data") for anyone holding the key and a phone number, so ADR-007 must say what happens to it on erasure. The ledger's actual legal basis is section 6(10) proof and Rule 8(3) logs, not a Consent Manager duty.

**Proposed ruling (needs Founder because it changes retention).** "Replace the fixed 7-year rule. Consent evidence and call logs containing personal data: minimum one year (Rule 8(3)), then erased unless a specific law requires longer; a default retention period longer than one year needs a named legal basis and a lawyer's sign-off. The audit chain can be kept longer only if it contains no personal data. Key destruction runs at the later of the erasure request and the Rule 8(3) one-year floor, subject to a lawyer's confirmation, and for that period the data is access-restricted. ADR-007 must cover the phone HMAC on erasure."

---

## Live tap and recording

### Q10. Call recording, live monitoring, supervisor whisper (Doc 09:122, SC-039)

**Claim or question.** Are there official rules on call recording, staff live monitoring and supervisor whisper (Telecommunications Act 2023, DPDP, TRAI, RBI for BFSI)? What disclosure or consent should be given?

**What the official source says.**

- Telecom Act 2023 section 20(2) deals with interception by Government order; the Interception Rules 2024 concern orders to authorised agencies. Section 42(2)(b): "Whoever directly or indirectly or through personation ... (b) intercepts a message unlawfully, shall be punishable with imprisonment for a term which may extend to three years, or with fine which may extend up to two crore rupees, or with both." The Act does not define when a private business monitoring its own customer calls is "intercepting unlawfully". Rules for what counts as lawful interception address Government orders.
- DPDP Act section 2(x): processing includes "collection, recording, organisation, structuring, storage ...". Recording is processing and needs a basis under section 4; Q9's reading applies. No DPDP provision mentions call recording or live monitoring specifically. Rule 6(1) requires access control and "visibility on the accessing of such personal data, through appropriate logs, monitoring and review".
- TRAI: TCCCPR does not regulate recording of business calls. Third Amendment EM para 8.xxi (p. 36) notes in passing that "recording calls involve several technical, legal and privacy issues and, therefore, cannot be mandated in routine" (on a proposal to analyse call recordings for complaints). This is a useful official acknowledgement, not a rule.
- RBI: "Guidelines on Recovery Agents engaged by banks", RBI/2007-2008/296, DBOD.No.Leg.BC.75/09.07.005/2007-08, 24 April 2008, para 2(iv): "Banks should ensure that there is a tape recording of the content / text of the calls made by recovery agents to the customers, and vice-versa. Banks may take reasonable precaution such as intimating the customer that the conversation is being recorded." The NBFC Responsible Business Conduct Directions 2025 (28 November 2025, updated 1 July 2026, Master Direction id 12942) contain no recording clause; paragraph 100 covers threatening calls and calling hours. Whether the commercial-bank consolidated Directions retain the 2008 recording rule was not checked in full, so this needs a BFSI-specific legal view for Surface C.
- Supervisor whisper to an LLM: no official text found addressing a human feeding an AI during a call. The risk is under general DPDP principles and the Doc 06 disclosure: if humans can listen and influence the call, the disclosure should say so.

**Source URL and date checked.** Telecom Act: https://www.dot.gov.in/static/uploads/2025/07/f9cded65465151e5743f10ec386f3ad9.pdf; Interception Rules 2024: https://www.dot.gov.in/static/uploads/2026/10/e1fcc9edddaea8612d9e71fff78a75ea.pdf; DPDP Act and Rules as listed; RBI circular: https://www.rbi.org.in/commonman/english/scripts/Notification.aspx?Id=347; NBFC Directions: https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12942. Checked 2026-11-08.

**Verdict.** No specific official rule on live monitoring or whisper found: `UNVERIFIABLE` beyond the general provisions above. Recording for a banking recovery use case: a 2008 RBI obligation to record (current status for commercial banks unconfirmed).

**Impact on the specs.** Doc 09:122's live tap, whisper and `FLAG_FOR_FINETUNE` go beyond what a caller would expect. They need a disclosure and access regime. SC-039 stands. `FLAG_FOR_FINETUNE` is Arohha's own purpose (Q8) and needs separate treatment, even with masking, because masked audio still contains voice.

**Proposed ruling (finalises SC-039, needs Founder).** "The opening line discloses AI and recording and monitoring, with the purpose, and offers a human alternative, in the tenant's language. Live tap: named QA and compliance roles only, a stated reason per session, session time limits, an audit row for every start, stop and whisper, whisper text subject to the verifier (SC-101), tenant opt-in required, and a kill switch. `FLAG_FOR_FINETUNE` needs a separate purpose and a lawful basis decided by a lawyer before any live call is used for training. Banking tenants: recording rules confirmed per regulator by a lawyer before onboarding."

---

## WhatsApp and payments

### Q11. WhatsApp Cloud API data location and prices (Doc 05:30, FR-02, FR-09, FR-13)

**Claim or question.** Where is message data stored and processed, and is there a local storage option for India? Are utility template prices ₹0.125 (Doc 05:30)? What are the template approval and business verification lead times?

**What the official source says.**

- Data privacy and security page: "Cloud API processes messages on servers in Meta data centers", "Messages have a maximum retention period of 30 days", and it refers to Local Storage where message data is stored in a designated country.
- Local Storage page: it specifies "where your message data is stored at rest"; "message content may be stored on Meta data centers internationally while being processed", for "up to 60 minutes" for Cloud API; "The contact book is hosted on Meta data centers, regardless of your local storage configuration". Enabling it needs an unregistered number and the setting `"status": "IN_COUNTRY_STORAGE_ENABLED"` with `"data_localization_region": "IN"` (example given).
- Phone number registration page lists supported regions for `data_localization_region`: APAC AU, ID, **IN**, JP, SG, KR; Europe DE, CH, GB; LATAM BR; MEA BH, ZA, AE; NORAM CA. India is listed.
- Pricing page (reflecting updates effective 1 October 2026): "Meta charges on a per-message basis"; per message delivered. The INR rate card file ("Cost per message in INR on the WhatsApp Business Platform, effective October 1, 2026"), India row: Marketing ₹0.8631, Utility **₹0.115**, Authentication ₹0.115, Authentication-International ₹2.4971, Service ₹0.115. Utility messages sent in an open customer service window became chargeable as of 1 October 2026 (`free_customer_service` changed to `regular`). Service messages: 1,000 free per business phone number per month. Volume tiers exist for utility and authentication. India-based accounts must be on INR by 31 December 2026 or Meta stops delivering from 1 January 2027 (quote: "as of January 1, 2027 Meta will no longer deliver the messages of non-INR Messaging accounts of eligible customers", eligible meaning Sold-To country India).
- Template review: "It can take up to 24 hours for an approval decision to be made." Template categorisation page: utility must be non-promotional and "Automatic category updates can apply to any approved template that does not meet the template category guidelines".
- Messaging limits: "Newly created business portfolios have a messaging limit of 250", higher tiers through verification, quality and scaling.
- Business verification: the Meta Business Help page could not be read by automated fetch (only its title loaded). A search result excerpt says a decision may take up to 14 business days; this is unverified. Partner-led verification is documented as "average turnaround time ... 5 minutes, but can take several hours" and is "only available to approved Select Solution and Premier Solution Partners".

**Source URL and date checked.**
- https://developers.facebook.com/docs/whatsapp/cloud-api/overview/data-privacy-and-security
- https://developers.facebook.com/documentation/business-messaging/whatsapp/local-storage/
- https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/registration
- https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing (INR rate card link is a signed Meta CDN file linked from that page; the row above was read from it on 2026-11-08)
- https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-review/
- https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-categorization
- https://developers.facebook.com/documentation/business-messaging/whatsapp/messaging-limits
- https://developers.facebook.com/documentation/business-messaging/whatsapp/solution-providers/partner-led-business-verification.md
Checked 2026-11-08.

**Verdict.** Local storage option for India: `CONFIRMED`, but data at rest only, not in use. Utility price ₹0.125 (Doc 05:30): `CHANGED`, list rate is ₹0.115 effective 1 October 2026 (volume tiers may lower it). "Utility inside the 24-hour window is free": `CHANGED`, chargeable from 1 October 2026. Template approval up to 24 hours: `CONFIRMED`. Business verification time: `UNVERIFIABLE` from Meta's own page.

**Impact on the specs.** With FR-09, WhatsApp stays on a mock, so nothing changes today. When it goes live, FR-02 cannot be fully met by Cloud API even with Local Storage, because message content may be processed abroad for up to 60 minutes. The founder should know this before lifting FR-09. FR-13's masked one-line format reduces but does not remove the issue. Doc 05:30 should use ₹0.115 and the per-message model. The 250 limit may constrain the missed-call bridge for new tenants.

**Proposed ruling.** "Doc 05:30 restated at ₹0.115 per delivered utility template (India, INR list, effective 2026-10-01), with volume tiers measured when live. FR-09 remains. Before lifting it, the Founder decides whether WhatsApp's global in-use processing (up to 60 minutes, per Meta) is acceptable under FR-02 for the content sent. Local Storage region `IN` is enabled if WhatsApp ever goes live."

### Q12. Razorpay (Doc 05, Doc 01:35)

**Claim or question.** UPI AutoPay mandate support, fees (missing from Doc 05's COGS), onboarding documents and lead time.

**What the official source says.**

- Razorpay pricing page: standard "2%" platform fee with "GST 18% applicable"; for UPI, "Zero MDR" on standard bank-to-bank UPI, but "a standard platform or technology fee of 2% will be applied". UPI Autopay product entry: "Pricing is customized based on business model, volumes, and use case. Contact Razorpay sales for a quote." Subscriptions: "Charged as per underlying payment method rates (2% for domestic cards). Contact sales for subscription-specific pricing."
- Razorpay UPI Autopay documentation: "The minimum mandate amount across all categories is ₹1", maximum mandate ₹2,00,000 for Financial Services and Insurance and ₹99,999 for all other categories, and "For regular industries, any subsequent debit above ₹15,000 requires the customer to approve the transaction via UPI PIN."
- Onboarding: Razorpay's 8 October 2026 onboarding article (vendor blog): CKYC route "activation in minutes" where records exist, paid assisted onboarding "activation within 8 business hours", document KYC review not time-boxed. Documents by entity type include entity identity, incorporation documents, signatory details, bank details, constitutional documents, authorisation and beneficial-owner information for companies, and proprietor identity, address, business proof and bank details for proprietorships. It says "This table is a preparation guide".

**Source URL and date checked.** https://razorpay.com/pricing/ (checked 2026-11-08); https://razorpay.com/docs/payments/payment-gateway/s2s-integration/recurring-payments/upi/?preferred-country=IN (checked 2026-11-08); https://razorpay.com/blog/faster-payment-gateway-onboarding-india/ (vendor blog dated 8 October 2026, checked 2026-11-08).

**Verdict.** UPI AutoPay support: `CONFIRMED`. Fees: list rates confirmed; UPI Autopay pricing is not published (`UNVERIFIABLE` until sales quotes, no sales contact made per the brief). Onboarding lead time: vendor-stated range only, no contractual commitment found (`UNVERIFIABLE` as a guarantee).

**Impact on the specs.** Doc 05's COGS omits payment fees (SC-076). At the published 2% plus 18% GST on the fee, a ₹600 top-up costs ₹14.16 (2.36%), which is about 14.16 paise per ₹6.00 minute if all usage is funded by top-ups (arithmetic on list rates; not measured, and the UPI Autopay rate may differ). Any AutoPay debit above ₹15,000 needs the customer's UPI PIN (per Razorpay's documentation), so Doc 05's default ₹1,200 auto-recharge (05:87) is below that threshold, and large top-ups will need customer action. Razorpay remains behind the mock for Phase 0 under FR-10.

**Proposed ruling.** "Doc 05 COGS adds payment gateway cost at the list rate of 2% plus GST until a Razorpay quote is obtained. Doc 05:86-87 auto-recharge amounts stay within the ₹15,000 UPI PIN threshold (default ₹1,200 is fine)."

---

## Lead times

### Q13. DLT registration for voice, 140 and 1600-series allocation

**Claim or question.** Official process and realistic timing (Doc 13's mock tag for DLT registration; FR-10).

**What the official source says.** The official framework: a Sender must register with an Access Provider (TCCCPR Regulation 3(2)); the Access Provider's DLT platform records Senders, Telemarketers, Headers, Consent Templates and Content Templates; Schedule-I item 1(4) "provides for physical verification and biometric authentication of the Senders before registration" (EM para 20.B.i, p. 55), and the Third Amendment allows TRAI to specify other methods. 140-series: register with an Access Provider. 1600: operators verify eligibility and obtain the undertaking. 1601 (only Phase I sectors): the DoT and TRAI letters above.

I found **no official lead time** in any regulation, direction or DoT letter for Sender registration on DLT, 140-series allocation, or 1600 or 1601 allocation to an end customer. The only official timing is the operator-side 90 days for Phase-I 1601 onboarding from 10 August 2026. The operators' DLT portals (Airtel, Jio) are JavaScript applications whose content could not be read. Vendor and aggregator blogs quote roughly 2 to 7 working days for DLT entity registration (unofficial, not relied on). Plivo-specific and carrier onboarding timing is in P0-V4.

**Source URL and date checked.** TCCCPR and Third Amendment EM as listed above; attempted https://www.airtel.in/business/commercial-communication/home and https://trueconnect.jio.com/ (title only loaded). Checked 2026-11-08.

**Verdict.** `UNVERIFIABLE`. No official lead time exists in what I could read. Realistic timing has to come from Plivo and operators during P0-V4 or from a real application, which is not allowed in Phase 0 (FR-10).

**Impact on the specs.** Treat DLT and series allocation as a dated external dependency with unknown duration, and keep it behind the FR-10 mock. Note that for most launch customers there is nothing to allocate on 1600 or 1601 at all, and the A2P declaration (Q4) is a new item in the onboarding path.

**Proposed ruling.** "DLT, 140-series and A2P declaration onboarding are tracked as external dependencies with no assumed duration. A real application to an operator is a founder-approved Sprint task."

---

## Summary of `UNVERIFIABLE` items and what was tried

| Item | Why | What was tried |
| :--- | :--- | :--- |
| Whether each carrier has re-enabled USSD forwarding under the 7 May 2026 letter | No statement exists | DoT site listing; needs SIM matrix |
| Whether 160-series numbers accept return calls (Q6) | No official statement | DoT letters, TRAI Directions, full-text search of Second and Third Amendments, vendor pages |
| Whether operators require a voice template at 140 registration (Q3) | Operator DLT portals are JavaScript apps | Airtel and Jio portal fetches returned only titles |
| Whether a real 10-digit service call by a non-BFSI tenant is compliant under Regulation 3(1) pending 1601 extension | Text is strict, practice differs; legal interpretation | Regulation text plus EM paragraphs cited in Q2 |
| Lead times for DLT and series allocation (Q13) | No official source; portals unreadable | As Q13 |
| Meta business verification review time | Help page did not render | Direct fetch; only title returned |
| Razorpay UPI Autopay fee | "Contact sales" | Pricing page and docs read; no sales contact per brief |
| Whether the Board now has members; whether the DPDP timeline has been shortened | Sources stop at May and January 2026 | MeitY site listing and search |
| Whether the commercial-bank Directions keep the 2008 recording rule (Q10) | Not checked in full | NBFC Directions read, commercial-bank Directions not |
| CGST section 36 (72 months) | Official copy not read | Search found no official hit |
| Gazette publication date of the Third Amendment | Not in the TRAI PDF; e-Gazette not reachable | TRAI PDF cover and Fourth Amendment note checked |

---

## List 1: Claims in Doc 06 and Doc 04 that must be corrected

**Doc 06**

1. Doc 06 title, 06:75 (heading), 06:3: "DPDP Act 2026". Correct to Digital Personal Data Protection Act, 2023 and DPDP Rules, 2025.
2. Doc 06:3: "Consent Manager Framework effective Nov 13, 2026". True only for Consent Manager registration (Rule 4, sections 6(9), 27(1)(d)), 13/14 November 2026. State that the main obligations commence 13/14 May 2027 and the SPDI Rules 2011 apply until then.
3. Doc 06:9: "immediate SIP trunk disconnection and fines of ₹2 Lakh to ₹10 Lakh". Replace with: complaint-threshold suspension of the resources used, 15-day barring of all resources on a first confirmed instance, one-year disconnection and blacklisting on subsequent instances, and restoration charges. The ₹2 to ₹10 lakh are financial disincentives on Access Providers for misreporting.
4. Doc 06:9: "standard 10-digit mobile numbers ... commercial outbound calls". Reword: promotional calls may only use 140-series, and BFSI service calls may only use 1600. Non-BFSI service calls from ordinary numbers are a lawyer question.
5. Doc 06:10: 9:00 AM. Correct to 10:00 to 21:00 IST default (TCCCPR Schedule-II, item 3, Note-1).
6. Doc 06:11: "1600/1601 ... BFSI, Regulated Entities, and Commercial Enterprises". Correct to: 1600 for Government and BFSI (RBI, SEBI, IRDAI, PFRDA regulated) with mandatory phases; 1601 only for TRAI-opened sectors (Utilities and Logistics/Courier today). "Commercial Enterprises" is wrong.
7. Doc 06:12: DPDP requires "data localization in India" and "clear disclosure when processing personal data via automated systems". Remove both as DPDP requirements (FR-02 and the disclosure remain product rules). "Verifiable, itemized consent records" to be reworded to section 6(10) proof and the Rule 3 notice.
8. Doc 06:12: add breach notification (Rule 7, 72 hours to the Board, without delay to the Data Principal) and children's data (section 9, Fourth Schedule).
9. Doc 06:34-40 (Router 2A): "Route via 1601 SIP Trunk or Verified Enterprise CLI". Series choice must depend on tenant eligibility and category, and include the A2P declaration check. "Verified Enterprise CLI" is undefined.
10. Doc 06:35, 06:37: "09:00 to 21:00" and "09:05 AM IST". Correct to 10:00 to 21:00 and 10:05 AM.
11. Doc 06:38: "Scrub against DLT DND Registry or Verified Explicit Consent". Scrubbing is an operator-side DLT function. Reword so the Gate stores consent and preference records and relies on operator scrubbing; add the per-recipient opt-in bands (Q3).
12. Doc 06:40: "Route strictly via 140 Trunk" stands, but add tenant-level 140 registration and A2P declaration.
13. Doc 06:46-50 runtime guardrail stands, with the Regulation 2(av) proviso as its legal basis (mixing makes a call promotional).
14. Doc 06:58: "display as +91 1601 XXX XXX" and "telecom networks block customers from dialing back 160-series numbers". The format is the ten-digit `1601ABCXXX`; the callback claim is unverified and must be removed until tested. Doc 06:67's customer-facing note must be removed.
15. Doc 06:61, 06:68-71: the bridge is keyed to 1600/1601 only, while launch customers cannot use those series. Generalise the trigger to eligible outbound service calls that went unanswered.
16. Doc 06:75, 06:105: "7-Year Immutable Consent Ledger" and `retention_expires_at DEFAULT ... 7 years`. Replace with purpose-bound retention and a one-year floor (Rule 8(3)), unless a specific law requires more. Doc 06:92-93 must say the phone token remains personal data under the Act and how it is handled on erasure.
17. Doc 06:97: `trai_series_used` values. Add 1600 and a declared non-series number, and an `a2p_declaration_ref`.
18. Doc 06:98: `dl_template_id`. Make optional and not per call; document that its semantics for voice are unconfirmed.
19. Doc 06:78-81: keep the Honest AI Disclosure as a product policy, and add recording and monitoring disclosure (Q10). Note: no TRAI or DPDP text mandates the AI disclosure.

**Doc 04**

1. Doc 04:9: "On 15 April 2024, ... suspended USSD-based unconditional call forwarding (`*401*`, `*21*`) ... to curb SIM-swap and OTP forwarding fraud". The circular named only `*401#`, and its stated reason was "misused in some unwarranted activities". Add that DoT's letter of 7 May 2026 superseded it on carrier implementation from 1 July 2026, with an activation SMS requirement.
2. Doc 04:11: "Arohha does NOT rely on USSD ..." and "DoT-Compliant". Keep the product decision (FR-04), but state it as a product choice, not as a regulatory prohibition. The claim about 100% of SIMs is already covered by SC-042.
3. Doc 04:14: the legal statement about phone settings stands, and the May 2026 circular now names "device settings" expressly. "100% legal, carrier-supported, and active" remains unproven (SC-042).
4. Doc 04:28: the "Legacy" drawer disclaimer must not imply USSD is illegal; it should describe carrier availability only, and warn about the carrier's activation SMS.

---

## List 2: Questions that need an Indian lawyer before launch

1. Does a clinic's, coaching institute's or D2C brand's genuine service or transactional AI call from an ordinary 10-digit or landline number, declared as A2P, comply with TCCCPR regulation 3(1), given that the 1600 and 1601 series are not available to them? What is the safest interim position?
2. Is Arohha a Sender, a Telemarketer with aggregator function, a Registered Cloud Communication Platform, or an authorised entity needing authorisation under the Telecommunications (Authorisation for Provision of Principal Telecommunication Services) Rules, 2026 (for example if it resells DIDs or numbers, per Doc 04:25)? Who must register, and who must make the Regulation 4 A2P declaration? What does the "no more than two telemarketers" limit mean for a CPaaS plus Arohha chain?
3. Exposure when one tenant triggers complaint thresholds on resources Arohha holds: what contractual and technical protection is adequate, and does TRAI's text allow per-tenant allocation that limits the blast radius?
4. Is a Speed-to-Lead AI call to a person who filled in a lead form a promotional call (140-series, DND rules) or something else, and does the 7-day inquiry rule work for it? What counts as "maintained in a verifiable form"?
5. DPDP roles and contracts: confirm Arohha as Data Processor and tenant as Data Fiduciary for calls, and draft the section 8(2) contract. Identify Arohha's own Data Fiduciary activities (QA, `FLAG_FOR_FINETUNE`, model tuning).
6. Is section 7(a) a valid basis for processing an inbound caller's data when an AI answers, and how does this interact with the SPDI Rules 2011 before May 2027 (medical information is sensitive)? Does a spoken yes satisfy section 6(1) and section 6(10) proof?
7. Recording and monitoring: is this interception under Telecom Act section 42(2)(b) in any scenario? What disclosure wording is enough? Are there state-level or sectoral rules? What is the position on supervisor whisper?
8. BFSI tenants on Surface C: confirm recording and retention rules per regulator (RBI 2008 recovery-agent circular status, SEBI and IRDAI requirements), and the 1600-series mandate for each.
9. Retention: is there any law that sets a retention period for consent evidence for a non-Consent-Manager company? What period is defensible? Is the Rule 8(3) one-year floor in conflict with a prompt erasure request, and how should this be sequenced?
10. Does cryptographic key destruction satisfy "erase" under sections 8(7) and 12(3)? What must happen to pseudonymous tokens and the audit chain after erasure?
11. Children's data: can a coaching institute's AI talk with minors, and how should age or parental status be handled for inbound calls?
12. DPDP commencement: the exact dates (13 versus 14 November 2026 and May 2027) and whether a shortened timeline is likely.
13. Could Arohha or a large tenant be notified as a Significant Data Fiduciary, and what would Rule 13(4) mean for us?
14. CERT-In directions: the tension between the 180-day logs in Indian jurisdiction (Direction) and the FAQ's statement on storing abroad, and the 6-hour reporting duty for Arohha as a body corporate (https://www.cert-in.org.in/PDF/CERT-In_Directions_70B_28.04.2022.pdf and https://www.cert-in.org.in/PDF/FAQs_on_CyberSecurityDirections_May2022.pdf).
15. Does the disclosure "AI assistant" suffice under consumer protection law (misleading practices), and is a stated identity such as "Meera" acceptable?
