# P0-V4: Plivo, Indian telecom and forwarding check

**Owner:** Role 07 (Senior Telecom Engineer)
**Brief:** `engineering/briefs/P0-V4-telecom.md`
**Sources:** official vendor, regulator and government pages, all fetched on **2026-11-08**. Plivo's documentation pages carry no last-updated date; pages that do show a date are noted. Airtel's call-forwarding text exists only as Airtel-owned blog articles, and those are labelled as blog sources.
**Nothing here was measured or tested.** This is a documentation check. The founder's Plivo account was not used. No account was created, no number was rented, no call was placed, no form was submitted and nobody at a vendor was contacted. Every cost figure below is a listed price or arithmetic on a listed price, and is marked as such. The real tests are the Doc 04 §3 SIM matrix and the Sprint 2 spike, which need the founder's approval.

---

## Summary in plain language

1. **Yes, Plivo terminates Indian inbound calls on our own SIP endpoint.** Plivo's SIP trunking product (Zentrunk) has inbound trunks with a Primary URI and a Fallback URI, and Plivo documents LiveKit as a supported target. It needs an India data region account, an India-registered business, KYC, and an endpoint physically in India.
2. **Audio fits FR-02. Stored data is not promised to stay in India.** Plivo says the India data region "anchors the Plivo side of your calls in-country, in Plivo's Mumbai region", and that calls where our SIP and media are not in India "fail rather than degrade" (hangup code 4590). However, Plivo defines "data region" by which numbers, services and payment methods you get, not by where data is stored. Its sub-processor list names Amazon Web Services for customer data storage with location "USA" and has no India row. Its privacy policy says personal data "resides in different locations around the globe". Where Plivo keeps call logs for Indian calls is not documented. Plivo does not support call recording on SIP trunks, which suits us.
3. **Number types on Plivo:** city landlines yes (022 and 080 named; 040, 011, 044 not confirmed in any public page); 10-digit mobile VMNs no ("select countries only (UK, Australia)"); toll-free not listed for India; 140-series yes, through Tata DLT only and only if the telemarketer entity is registered in Mumbai or Karnataka; 160-series for BFSI only. Doc 04:25, Doc 09:65, Doc 09:81 and Doc 09:104 assume inventory Plivo does not sell.
4. **Decisive finding: Plivo's documentation says nothing about `Diversion` or `History-Info`.** A full-text search of Plivo's complete documentation found zero occurrences of either. `X-PH-*` headers are customer-set headers; none carries the original called number. The nearest thing is `ForwardedFrom`, a parameter on the HTTP answer URL of the Voice API path (not SIP trunking), which Plivo itself labels "Carrier-dependent". So the shared-DID design in Doc 04 §2 cannot be confirmed from documents.
5. **Failover:** a Fallback URI exists and is a SIP URI only. No phone-number fallback is documented for Zentrunk, and no timeout setting exists on the trunk or URI objects, so the 1500 ms bypass, the 3-second health probe and the 302 in Doc 08:25-30 are not documented Plivo features. Plivo's Voice API path gives more control but has different cost and latency.
6. **Prices (list, India):** ₹0.38/min inbound and outbound, 30-second pulse (₹0.19 per pulse against Doc 05:25's ₹0.20), ₹200/month number rental, no trunk or channel fee listed, GST 18% extra. Capacity: 50 concurrent calls account-wide by default on the self-serve plan, and calls above the limit are rejected, not queued. More needs the Enterprise plan, which starts at ₹1,00,000/month.
7. **Airtel IQ and Tata Tele are not confirmed.** Both publish enquiry forms and no eligibility, document list or lead time. Tata's Smartflo SIP trunking is described as "Alpha Release with limited availability" (November 2025 changelog). Airtel IQ's public page describes hosted features, not a SIP trunk to a customer's endpoint.
8. **Forwarding reality:** the iOS path in Doc 04:16 matches Apple's current guide, but iOS offers only unconditional forwarding; Apple sends busy and no-answer forwarding to the carrier. Apple also blocks links that ask people to turn on call forwarding, which affects any deep-link in Doc 04 Path B on iPhone. Samsung's official page matches the Android path in Doc 04:17; no official Google Phone app page on forwarding was found. MyJio has an official help page; Airtel has only blog articles, and Airtel's "Call Manager" article is about a call-alert feature, not forwarding.
9. **Lead times (vendor estimates, not measured):** trunk provisioning instant; 080/022 KYC "typically within 5 minutes"; 140-series about 5 to 10 business days; 160-series about 7 to 14 business days. Airtel and Tata publish none.

**Decisions needed from the founder (money, so outside the Chief Architect's authority):** whether to accept the Enterprise plan floor for capacity above 50 concurrent calls, and whether to approve the physical forwarded-call tests. See the "Items for the founder" section.

---

## How this check was done

Plivo's documentation pages were read as raw Markdown (`https://www.plivo.com/docs/<path>.md`, the format Plivo publishes for machine reading) so quotes are exact, and the whole documentation set was searched as one file (`https://www.plivo.com/docs/llms-full.txt`, about 3.9 MB). Pricing pages were read as raw HTML and the rupee figures confirmed in the markup. Apple's and Jio's pages were read as raw HTML. Other sources were fetched directly and the relevant sentences extracted. No account, credential, sign-in, paid action or contact form was involved.

Fetches that failed, recorded so nobody assumes these were read:

- `samsung.com/in/...` call forwarding URL: HTTP 404 (Samsung's Philippines page was read instead).
- Xiaomi UK support article KA-36331: HTTP 403.
- Older Jio FAQ URL under `/en-in/faq/...`: redirects to Jio's not-found page.
- TEC study paper on IP interconnect: HTTP 404 at the URL returned by search.
- TRAI Direction of 10 August 2026 (1601 series): the PDF is a scanned image that could not be converted to text here.
- TEC adoption of 3GPP TS 29.235: the PDF text could not be extracted here.

---

## Q1. Does Plivo terminate Indian inbound calls on our own SIP endpoint?

- **Claim or question:** Docs 02:16, 02:36, 08:14 and FR-07 name a telecom vendor delivering SIP to our LiveKit cluster in Mumbai. Brief Q1 also asks about India-specific restrictions.
- **What the official source says:**
  - "Zentrunk, Plivo's SIP trunking service, provides global coverage for your outbound and inbound voice calls, working with your current cloud or on-premises communications infrastructure." "No minimum spends, carrier negotiations, or long-term contracts are required, and you can provision SIP trunks instantly using our console." (Quickstart)
  - "Only inbound trunks can be attached to phone numbers." Inbound trunks "Route calls from Plivo to your PBX/infrastructure" with `primary_uri_uuid` and `fallback_uri_uuid`. (Quickstart; Trunks API)
  - SIP trunking is available in the India data region: the plans table marks "Voice & SIP Trunking" as included for India Professional and Enterprise, and there is an India SIP pricing page.
  - LiveKit is a documented target: "Connect Plivo SIP trunking to LiveKit to enable your voice AI applications to make and receive phone calls through Plivo's global voice network." The guide's India warning reads: "If your calls are made from a Plivo India phone number, or you're dialing numbers in India, you must enable region pinning for your LiveKit project. This is a regulatory requirement; calls will fail to connect otherwise."
- **India-specific restrictions (exact words):**

  | Restriction | Plivo's text | Source page |
  | :--- | :--- | :--- |
  | Business location | "Only businesses registered in India can: Rent Indian phone numbers, Make domestic calls within India, Use India domestic routes." | India Calling Regulations |
  | Account region | "For India calls, the data region must be **India**". "The data region of an organization cannot be changed after it is created." | Calling in India |
  | Calling scope | "In the India data region, calling is restricted to India in line with local compliance requirements." | Plans FAQ |
  | KYC | "Renting an India number and placing calls from an India number both require a compliance application in `accepted` status". | India Number KYC |
  | Endpoint location | "your orchestration platform must terminate SIP and media on infrastructure in India. A platform deployment in another region cannot legally carry the call." | Calling in India |
  | Both legs in India | "Both legs of a call must originate and terminate within India. Violating this causes calls to fail with `violates_media_anchoring` hangup cause." | India Calling Regulations |
  | Caller ID | "Must use Plivo-rented Indian phone number". "India: Verified Caller ID is not supported." | India Calling Regulations; Numbers overview |
  | Number series | Landline series "Service and transactional calls only. Promotional content is strictly prohibited"; 140 "Promotional voice calls only"; 160 "Service and transactional calls — BFSI sector only". | India Calling Regulations |
  | Not inbound only | Inbound and outbound are both offered ("Make calls to PSTN", "Receive calls from PSTN"). | SIP coverage, India |

  Plivo does not state any further IP-to-PSTN rule. Whether Arohha itself needs any DoT registration to run a platform of this kind is a legal question and is left to P0-V5.
- **Source URLs and date checked:**
  - https://www.plivo.com/docs/sip-trunking (checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking/api/trunks (checked 2026-11-08)
  - https://www.plivo.com/docs/faq/account/plans (checked 2026-11-08)
  - https://www.plivo.com/docs/voice-agents/sip-trunking/integration-guides/livekit (checked 2026-11-08)
  - https://www.plivo.com/docs/voice-agents/sip-trunking/deploy/calling-in-india (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/concepts/india-calling (checked 2026-11-08)
  - https://www.plivo.com/docs/numbers/rent-india-numbers (checked 2026-11-08)
  - https://www.plivo.com/docs/numbers (checked 2026-11-08)
  - https://www.plivo.com/sip-trunking/coverage/in/ (checked 2026-11-08)
- **Verdict:** `CONFIRMED`. How Plivo decides that an endpoint is "in India" is not documented, and the platform table lists LiveKit only through LiveKit Cloud region pinning, so behaviour with self-hosted LiveKit on an Indian IP (Docs 02, 08, 12) is `UNVERIFIABLE` until tested.
- **Impact on the specs:** FR-07 is implementable. Doc 02:36's trunk description stands. Plivo's account region is a hard prerequisite: an account created in the US data region cannot rent Indian numbers and cannot be switched.
- **Proposed ruling:** "Plivo Zentrunk inbound trunks are the primary India trunk. The Plivo organization must be in the India data region. Our SIP endpoint must terminate in India, and any hangup code 4590 is treated as an FR-02 alarm."

---

## Q2. Where is call media handled, and where are recordings and logs stored?

- **Claim or question:** Docs 02:36, 08:4, 08:10 and FR-02 require audio to stay physically in India on primary and failover paths. Doc 04:47 places our edge in AWS Mumbai.
- **What the official source says:**
  - **PoPs in India:** Plivo's Zentrunk table lists an India row with signalling and media ranges `15.207.90.192/31`, `204.89.151.128/27`, `204.89.151.160/27`, ports 5060 UDP/TCP and 5061 TLS, media 10000 to 30000. The Technical Specifications page's data centre table has "Asia Pacific | Singapore, Sydney, Mumbai". **Only one Indian location is documented.**
  - **Pinning:** "You choose a data region when you create your Plivo account. For India calls, the data region must be **India**: this is what anchors the Plivo side of your calls in-country, in Plivo's Mumbai region." "Calls that violate this fail rather than degrade" (hangup 4590, "India media anchoring violation: the platform endpoint is not in India").
  - **Caution from the same documents:** the Quickstart advises whitelisting every region "as calls might get routed through a different region in the event of a service disruption in a specific region". This is general text with no India carve-out. Plivo does not say whether an India data region call can ever be re-routed, or what happens if Mumbai is down.
  - **Documentation inconsistency to record:** the Quickstart's IP table includes the India row, but the Technical Specifications page's CIDR table omits India and Singapore. The Voice API firewall page gives a different Mumbai RTP list (`204.89.151.64/26`, `204.89.151.128/25`).
  - **Recordings:** Technical Specifications: "Call recording and T.38 fax are not supported." So on the Zentrunk path Plivo records nothing and recording happens in our own stack. (The SIP REFER FAQ loosely refers to configuring recording on a trunk; the specification page is the explicit statement.) On the separate Voice API path, recordings are stored by Plivo; the pricing page says "recording storage is free for 90 days", while the Record XML page says "they're deleted after 30 days", which is a contradiction. API samples show `s3.amazonaws.com` URLs. Storage location for Indian recordings is not documented.
  - **What "data region" means:** "During signup, you select a **Data Region** that determines which phone numbers and services you can access." The FAQ table describes only numbers and payment methods. No page says it controls where call logs or other data are stored.
  - **Call logs:** "**Logs > SIP Trunking** shows your trunk call activity, including rejected calls, for the last 30 days." The Calls API: "You can retrieve only calls from the last 90 days." Storage location is not stated.
  - **Privacy policy (last updated 27 May 2026):** "The personal data that Plivo receives from you resides in different locations around the globe." "we generally retain all the data that you generate as part of your relationship with Plivo for seven (7) years after you close your account".
  - **Sub-processors (last updated August 13, 2025):** "Amazon Web Services, Inc." "Provide our cloud infrastructure environment and storage of our customer data", location "USA". India does not appear on the page. The security page says Plivo uses "cloud storage and compute services from Amazon Web Services (AWS)" and states no region.
- **Source URLs and date checked:**
  - https://www.plivo.com/docs/sip-trunking (checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking/concepts/technical-specifications (checked 2026-11-08)
  - https://www.plivo.com/docs/voice-agents/sip-trunking/deploy/calling-in-india (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/concepts/firewall-network-configuration (checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking/concepts/sip-refer (checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking/api/calls (checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking/concepts/account-limits (checked 2026-11-08)
  - https://www.plivo.com/docs/faq/account/account-management (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/xml/record (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/api/recordings (checked 2026-11-08)
  - https://www.plivo.com/voice/pricing/in/ (checked 2026-11-08)
  - https://www.plivo.com/legal/privacy/ (checked 2026-11-08; policy dated 27 May 2026)
  - https://www.plivo.com/legal/subprocessors/ (checked 2026-11-08; page dated August 13, 2025)
  - https://www.plivo.com/security/ (checked 2026-11-08)
  - https://docs.livekit.io/telephony/features/region-pinning/ (checked 2026-11-08)
- **Verdict:**
  - Media in India, with a Mumbai PoP and fail-closed behaviour: `CONFIRMED` as documented requirements. LiveKit Cloud offers region code `india`; its docs do not say where media is processed (see P0-V3).
  - That a Mumbai outage never re-routes media abroad: `UNVERIFIABLE`. Plivo does not say.
  - Where Indian call logs and recording files are stored: `UNVERIFIABLE`. The sub-processor list and privacy policy suggest they are not limited to India.
  - No Plivo recording on Zentrunk: `CONFIRMED`.
- **Impact on the specs:** FR-02's audio requirement is met on the Zentrunk path as documented. Doc 08:4's Hyderabad and Delhi regions have no Plivo equivalent; Plivo documents only Mumbai. SC-072's IP allow-list should be seeded with the India row only, so a call that arrives from another region is rejected, which is what FR-02 wants. CDRs and SIP debug captures contain caller and called numbers; if those leave India, that is a compliance question that FR-02's wording (audio, transcripts, prompts, inference) does not cover but DPDP review should.
- **Proposed ruling:** "FR-02 is met for audio on Plivo Zentrunk. Call recording is done only in our own India stack. Plivo call logs are treated as possibly leaving India until Plivo confirms otherwise in writing; Compliance (P0-V5) to decide whether that is acceptable. The SC-072 allow-list starts from Plivo's India IP row, and Plivo must confirm those ranges in writing because its pages disagree."

---

## Q3. Which Indian number types does Plivo sell, with what documents and lead time?

- **Claim or question:** Doc 04:25 and Doc 09:81 promise city DIDs (`040`, `080`, `022`, `011`, `044`) and 10-digit mobile VMNs ("`+91 98XXXXXXXX` / `+91 79XXXXXXXX`"), live in "3 seconds" (Doc 04:26) with "Instant search and 1-click allocation" (Doc 09:81). Doc 09:65 and 09:104 assume `1601` and `140` trunks on the telecom vendor.
- **What the official source says:**

  | Type | Plivo's text | Source | Verdict |
  | :--- | :--- | :--- | :--- |
  | City landline | "Landline series (e.g., 022, 080)". FAQ: "India landline numbers — the 022, 080, and other city series". KYC: "For 080/022 numbers, review is automated". The pricing page lists only "Domestic Numbers". | India Calling Regulations; Number KYC | `CONFIRMED` for 022 and 080. `040`, `011`, `044`: `UNVERIFIABLE`. No public page lists cities, and the number search needs a signed-in account. |
  | 10-digit mobile VMN | "Mobile numbers support SMS and voice. Plivo offers mobile numbers in select countries only (UK, Australia)." | Numbers overview | `REFUTED` for Plivo. |
  | Toll-free | Toll-free exists generally ("prefixes like 1800 or 800"), but India's pricing and number pages list only "Domestic Numbers". | Numbers overview; pricing | `UNVERIFIABLE`. Not listed for India. Treat as unavailable until Plivo confirms. |
  | 140-series | "Promotional voice calls only — additional setup required". "Plivo currently accepts 140-series provisioning only when the **TM entity is registered in Mumbai or Karnataka**." "Plivo currently provisions 140 and 160-series numbers exclusively through Tata Teleservices". | 140-Series Numbers | `CONFIRMED` with those conditions. |
  | 160-series | "160 series" "BFSI businesses only". "160-series numbers are allocated only to BFSI ... entities that hold a valid licence or registration from a recognized financial regulator." | 160-Series Numbers; Number KYC | `CONFIRMED` for BFSI only. `REFUTED` for non-BFSI tenants on Plivo. Plivo's pages do not mention a 1601 series. |

- **Documents:**
  - The India KYC page says "Submit any **one** of the following documents": GST Certificate, Certificate of Incorporation, or Udyam Registration Certificate. "Business PAN alone is not accepted." "**Your first compliance application must be sealed and signed.**"
  - **Documentation inconsistency:** the Compliance API page says that for Indian local business numbers "the following documents are required": a registration certificate and a GST Registration Certificate, both file uploads, and "Submitting the same file for both document slots will be rejected". The phone number pricing page lists "Certificate of Incorporation, GST". Plivo should confirm which applies.
  - **Reseller rule, which matters for us:** "**Direct Brand** | Place calls for your own business | One compliance application" and "**Reseller** | Offer communication services to others | Separate application per customer". My reading is that Arohha is a Reseller, because tenants are the businesses receiving the service. That is an inference from Plivo's definitions and needs Plivo's confirmation.
  - **Lead times:** "For 080/022 numbers, review is automated — you receive an acceptance or rejection typically within 5 minutes." 140-series "**~5–10 business days**". 160-series "**~7–14 business days**".
  - **Porting:** "Number porting is available for **US and Canada only**." India numbers cannot be ported in through this process.
- **Source URLs and date checked:**
  - https://www.plivo.com/docs/numbers (checked 2026-11-08)
  - https://www.plivo.com/docs/numbers/rent-india-numbers (checked 2026-11-08)
  - https://www.plivo.com/docs/numbers/compliance (checked 2026-11-08)
  - https://www.plivo.com/docs/numbers/phone-numbers (checked 2026-11-08)
  - https://www.plivo.com/docs/numbers/number-porting (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/concepts/india-calling (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/concepts/140-series-provisioning (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/concepts/160-series-provisioning (checked 2026-11-08)
  - https://www.plivo.com/phone-numbers/pricing/in/ (checked 2026-11-08)
  - https://www.plivo.com/sip-trunking/pricing/in/ (checked 2026-11-08)
- **Verdict:** as tabled above. Doc 04:25's mobile VMN: `REFUTED`. Doc 04:26's "3 seconds" and Doc 09:81's "instant": `REFUTED` for a tenant not yet KYC-accepted; even Plivo's automated path is "typically within 5 minutes". They hold only if a tenant's KYC is already accepted and a number is already rented and attached.
- **Impact on the specs:** Doc 04:25 and Doc 09:81 cannot promise VMNs. Doc 10:167's `DEDICATED_MOBILE_VMN` has no Plivo inventory behind it. Doc 09:65 and 09:104's `1601` trunks do not exist on Plivo for non-BFSI tenants. Plivo's 140-series route depends on where our entity is registered, which the founder must confirm. Since Hyderabad numbers (Doc 04:16's example DID, `040`) are central to the product, 040 availability needs checking in the console before the UI shows it. If Plivo treats us as a Reseller, each tenant needs its own accepted KYC application and its own documents, so a warm pool works only if those applications exist first. The KYC page also says a number attached to a subaccount's application "can't move to another subaccount or back to your main account", so a pool must not be held in subaccounts.
- **Proposed ruling:** "Doc 04:25 and Doc 09:81: remove the 10-digit mobile VMN from the launch inventory. City numbers are limited to series confirmed in the Plivo console, with 022 and 080 documented today. Doc 04:26's 3 seconds and Doc 09:81's instant become 'after the tenant's KYC is accepted', with Plivo's 'typically within 5 minutes' stated as a vendor estimate. Doc 09:65 and 09:104: 1601 is removed from the Plivo inventory unless a BFSI tenant applies; 140-series stays subject to Tata DLT and the Mumbai or Karnataka telemarketer registration rule."

---

## Q4. Does Plivo pass `Diversion` or `History-Info` to our SIP endpoint?

- **Claim or question:** Doc 04:34-74 and Doc 02:33-42 route a forwarded call to the tenant by reading `Diversion` (RFC 5806) or `History-Info` (RFC 7044) from the INVITE. Doc 08:30's loop-prevention guard also depends on `Diversion`. Doc 04:70 lists a custom CPaaS header as priority 3.
- **What the official source says:**
  - **`Diversion` and `History-Info`:** Plivo's complete documentation was searched as one file (`llms-full.txt`, about 3.9 MB, fetched 2026-11-08) for `Diversion`, `History-Info`, `RFC 5806`, `RFC 7044`, `Redirecting Number`, `Original Called`, `OriginalCalled` and `Redirected-From`. **There are no occurrences of any of them.** Plivo's trunk, origination URI, hangup-code, debug-log and LiveKit pages do not mention forwarded-call headers.
  - **`ForwardedFrom` (Voice API path only):** the Voice XML overview lists "`ForwardedFrom` | Original number (if call was forwarded). Carrier-dependent", under "Call Forwarding", as a parameter sent to your XML endpoint. The Application API lists "ForwardedFrom | Present only for forwarded calls". These are HTTP parameters for the Voice API (XML application) path, and the documentation does not say they apply to Zentrunk. Zentrunk has no such callback: "ZenTrunk has no webhook callbacks." (Carrier Failover page)
  - **`X-PH-*`:** "Plivo SIP headers are always prefixed with `X-PH-`." They are headers the customer sets: "You can use custom SIP headers to pass information (such as customer ID or product information) from a front-end application to a back-end application". They are added through `sipHeaders` on `<Dial>`, `<Number>` and `<User>` or the Make Call API's `sip_headers`, and arrive with the `X-PH-` prefix, or without it when the inbound leg used SIP authentication. The Trunks API has no custom-header field. **No documented `X-PH-*` header carries the original called number.**
  - **Connect External Numbers,** the only page on forwarded calls arriving at a Plivo number ("DID forwarding"), routes the call to an XML application and mentions no header. It also gives forwarded calls this trade-off: "Three call legs (caller → provider, provider → Plivo number outbound, Plivo number inbound). Higher cost and latency."
  - **LiveKit's side (P0-V3 covers the rest):** if the INVITE does carry these headers, LiveKit documents ways to read them. `SIP_ALL_HEADERS` maps "all headers to `sip.h.*` attributes"; `headers_to_attributes` is limited ("you can only map `X-*` headers"); and the `lk.sip.GetRemoteHeaders` RPC "can read headers beyond the `X-*` set". The attribute route is asynchronous, so the timing against Doc 04:54's lookup must be proven in the spike.
- **Source URLs and date checked:**
  - https://www.plivo.com/docs/llms-full.txt (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/xml/overview (checked 2026-11-08)
  - https://www.plivo.com/docs/account/api/application (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/concepts/carrier-failover (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/xml/routing (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/concepts/sip-authentication (checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking/api/trunks (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/use-cases/connect-external-numbers (checked 2026-11-08)
  - https://docs.livekit.io/reference/telephony/sip-api/ (checked 2026-11-08)
  - https://docs.livekit.io/telephony/accepting-calls/workflow-setup/ (checked 2026-11-08)
- **Verdict:**
  - `Diversion` and `History-Info` pass-through on Zentrunk: `UNVERIFIABLE`. Plivo documents neither that they pass through nor that they are stripped. Only a real forwarded call can answer this.
  - `X-PH-*` carrying the original called number: `REFUTED` as documented. These are customer-supplied headers.
  - `ForwardedFrom`: `CONFIRMED` to exist on the Voice API path. Plivo marks it "Carrier-dependent", so its availability on Indian carriers is `UNVERIFIABLE`.
- **Impact on the specs:** Doc 04 §2 cannot be accepted as the launch design on documents alone. Three separate things must all hold for it to work, and none is documented: (1) the forwarding mobile carrier sends the redirect information on the interconnect to Plivo's upstream carrier, (2) that carrier hands it to Plivo, and (3) Plivo passes it to our INVITE. Doc 04:70's `X-Exotel-Redirected-From` has no Plivo equivalent on the trunk path. Doc 08:30's loop guard cannot rely on `Diversion`; it must compare the tenant's stored fallback number against the owner's forwarded number instead.
- **Proposed ruling:** "Doc 04 §2 is a hypothesis until the Doc 04 §3 forwarded-call tests pass on Plivo. Dedicated one-to-one DID routing on the `To` number is the launch design, and the parser's Diversion and History-Info priorities stay in place for tenants where those tests prove the header arrives. Doc 04:70's custom header is replaced by Plivo's `ForwardedFrom` only if the Voice API path is adopted. Doc 08:30's loop guard is based on the tenant's configured fallback number, not on `Diversion`."

---

## Q5. Failover when our SIP cluster does not answer

- **Claim or question:** Doc 08:14 (secondary trunk via DNS SRV in under 250 ms); Doc 08:25-30: a 3-second edge health probe, a 1500 ms SIP timeout, and a `SIP 302` or bridge to `fallback_human_e164`.
- **What the official source says:**
  - **Secondary endpoint exists:** "The Primary URI is the FQDN or IP address to which all calls are forwarded first. If the Primary URI is unresponsive, calls will be forwarded to the Fallback URI." API: "Primary URI | Default destination for inbound calls", "Fallback URI | Used when primary is unreachable or returns error". "If primary fails, Plivo automatically routes to fallback".
  - **Limits of that:** the Trunk object has one `primary_uri_uuid` and one `fallback_uri_uuid`. A URI is "FQDN or IP address of your VoIP infrastructure". Allowed formats are IP, IP with port, FQDN, FQDN with port and SIP URI. **Plivo documents no way to fall back to a phone number on a trunk,** and no trunk or URI parameter for a timeout, retry count or health check.
  - **Timeouts exist but are not exposed:** hangup codes include `4170 request_timeout_customer` ("No response from your PBX") and `5340 server_timeout` ("Your PBX timeout"). No value is documented, and no setting.
  - **Health probe:** Plivo's only documented probe is customer-initiated: "Send pings to the outbound trunk URI only", "Maximum frequency: 1 ping per 10-15 seconds", "Higher frequency may trigger blocking". Plivo does not document any health check from its side towards our origination URIs. DNS SRV-based failover on origination URIs is not documented.
  - **Carrier failover is outbound only:** "Carrier failover applies to outbound calls. Incoming call behavior follows your standard number configuration." For India, outbound failover needs High Availability numbers from a different carrier, which are billed as a separate rental: "Indian telecom regulations tie phone numbers to specific carriers."
  - **Mid-call handoff is documented:** SIP REFER on inbound trunk calls to a phone number: "Use it for inbound call handoffs to a human agent." "The `Refer-To` URI must use your SIP trunk domain (ending in `.zt.plivo.com`). Transfers to arbitrary SIP URIs or external domains are blocked." "For inbound calls, the transfer target sees the original caller's number." It needs our endpoint to be alive. "The original call leg and the transfer leg are billed as separate call records."
  - **Voice API path as an alternative (documented but different):** a number can point at an Application with `answer_url` and `fallback_answer_url` ("Fallback URL if answer_url fails"). `<Dial>` has `timeout` ("Seconds to wait for answer", an integer), `action` (URL "to receive dial completion status"), and `<Number>` and `<User>` targets. Webhook timing is controllable: connection timeout `ct` 100 to 10000 ms, read timeout `rt` 100 to 40000 ms, total timeout `tt` 100 to 55000 ms. Two cost notes: "If a call is forwarded via `<Dial>`, both legs (A-leg and B-leg) are billed separately once each is answered", and the SIP `<User>` leg rate is not listed on the India pricing page.
- **Source URLs and date checked:**
  - https://www.plivo.com/docs/sip-trunking (checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking/api/origination-uris (checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking/api/trunks (checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking/concepts/technical-specifications (checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking/troubleshooting/zentrunk-hangup-codes (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/concepts/carrier-failover (checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking/concepts/sip-refer (checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking/concepts/sip-refer-inbound (checked 2026-11-08)
  - https://www.plivo.com/docs/account/api/application (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/xml/routing (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/concepts/callback-configurations (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/api/calls (checked 2026-11-08)
  - https://www.plivo.com/voice/pricing/in/ (checked 2026-11-08)
- **Verdict:**
  - Secondary SIP endpoint on the trunk: `CONFIRMED` (one Fallback URI, SIP only).
  - Fallback to a phone number on the trunk: `REFUTED` as documented; only SIP URIs are defined.
  - Controlling the timeout on the trunk: `REFUTED` as documented; no setting exists. The actual timeout value is `UNVERIFIABLE`.
  - Doc 08:25's 3-second probe and Doc 08:28's 1500 ms and 302 as Plivo features: `REFUTED` as documented. Whether Plivo follows a 3xx from an origination URI is `UNVERIFIABLE`.
  - Mid-call human bypass by REFER: `CONFIRMED`, subject to testing Indian caller-ID behaviour on the transfer leg, since Plivo's India pages say outbound caller ID must be a Plivo number while the REFER page says the original caller's number is shown.
- **Impact on the specs:** Doc 08 §2's promise needs a design change. There are three candidates, and one must be chosen after a test: (a) Fallback URI to a second India endpoint, documented, but the caller is lost if both fail; (b) point the number at a Voice API application, which gives `<Dial>` control, a phone-number fallback and `ForwardedFrom`, at the cost of an extra webhook, two billed legs and a new India-hosted dependency; (c) set the Fallback URI to a Plivo application URI (`sip:{app_id}@app.plivo.com`), an undocumented combination that needs testing. Doc 08:14's secondary carrier cannot give inbound failover for a given DID, because numbers are tied to carriers and India numbers cannot be ported in. Doc 08:30's loop guard is addressed in Q4.
- **Proposed ruling:** "Doc 08:25-30's probe, 1500 ms timeout and 302 are removed as claims about Plivo. The requirement stays: a caller is never lost and audio never leaves India. Sprint 2 tests options (a), (b) and (c) above and records the choice. The mid-call failure path uses SIP REFER. Doc 08:14's 'under 250 ms' is not claimed for inbound calls."

---

## Q6. India prices and concurrency

- **Claim or question:** Doc 05:25 assumes ₹0.20 per 30-second pulse. Doc 10:173 defaults `max_concurrent_channels` to 60.
- **What the official source says:**

  | Item | Listed price (India) | Source |
  | :--- | :--- | :--- |
  | Inbound, Domestic Numbers | ₹0.38/min | SIP pricing India |
  | Outbound, Domestic Numbers | ₹0.38/min | SIP pricing India |
  | Billing pulse | "Pulse is 30 seconds." "In the India data region, Voice API and SIP Trunking calls are billed at a standard **30/30** (30-second pulse)." | SIP pricing India; Billing Concepts |
  | Number rental, Domestic Numbers | ₹200/month | SIP pricing India |
  | Secure Trunking | ₹0.00/min | SIP pricing India |
  | Setup, trunk or channel fee | Not listed | SIP pricing India |
  | Voice API, Domestic Calls | ₹0.38/min both directions | Voice pricing India |
  | Browser SDKs and WebRTC | ₹0.25/min | Voice pricing India |
  | Audio streaming | Included | Voice pricing India |
  | Call recording | ₹0.00/min, "recording storage is free for 90 days" (Voice API path) | Voice pricing India |
  | High Availability fallback number | "billed at the standard monthly rate for India local numbers — in addition to your primary number" | Carrier Failover |
  | GST | "18% charged on all invoiced amounts" | Taxes FAQ |

  Plivo lists no volume rate publicly ("Need volume pricing or a country-specific quote? Contact support.").

- **Concurrency:** "Concurrent calls are governed by your account-level concurrency limit rather than by the trunk". "There are no restrictions or limitations on channels or ports." The India data region table: Professional "2 (default)" outbound CPS and "50 (default)" concurrent calls; Enterprise "Set by your contract". "In the India data region, Plivo sells capacity as concurrency. Professional accounts start at 50 concurrent calls." "SIP Trunking rejects every call above a limit. It never queues." Every PSTN leg counts, inbound and outbound, and REFER legs count. "SIP-to-SIP calls and WhatsApp calls do not count". "There are no calls-per-second constraints for inbound trunks". Enterprise "from ₹1,00,000/month" (Plans FAQ). The Professional plan's maximum usage limit is ₹2,50,000 per month. Plivo notes that new accounts default to a $1,000-per-month usage limit, raisable to that maximum in the console.
- **Source URLs and date checked:**
  - https://www.plivo.com/sip-trunking/pricing/in/ (checked 2026-11-08)
  - https://www.plivo.com/sip-trunking/coverage/in/ (checked 2026-11-08)
  - https://www.plivo.com/voice/pricing/in/ (checked 2026-11-08)
  - https://www.plivo.com/phone-numbers/pricing/in/ (checked 2026-11-08)
  - https://www.plivo.com/docs/faq/billing-and-invoices/billing-concepts (checked 2026-11-08)
  - https://www.plivo.com/docs/faq/billing-and-invoices/taxes (checked 2026-11-08)
  - https://www.plivo.com/docs/faq/account/plans (checked 2026-11-08)
  - https://www.plivo.com/docs/faq/account/account-management (usage limit; checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking/concepts/account-limits (checked 2026-11-08)
  - https://www.plivo.com/docs/sip-trunking (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/concepts/carrier-failover (checked 2026-11-08)
- **Verdict:** `CONFIRMED` that Doc 05:25's ₹0.20 per pulse covers the list rate. Computed from the listed price, not measured: ₹0.38 per minute at a 30-second pulse is ₹0.19 per pulse, 1 paisa under the budget, and it is a whole number of paise. `REFUTED` that Doc 10:173's per-number channel limit means anything on Plivo; capacity is account-wide.
- **Impact on the specs (computed from listed prices, not measured):**
  - A 61-second call bills 3 pulses, ₹0.57, before GST.
  - Doc 05:25 omits number rental. A dedicated DID at ₹200/month needs about 46 retail minutes a month to cover the rent at Doc 05's own (unmeasured) contribution of ₹4.40 per minute. ₹200 / ₹4.40 = 45.5. An HA fallback number doubles that.
  - GST at 18% is charged on invoices; treatment is a tax question and is not assumed here.
  - Transfer legs and `<Dial>` legs are billed separately, so human bypass minutes cost at least twice the telephony rate.
  - Above 50 concurrent calls the Enterprise floor of ₹1,00,000/month applies, which is about 2.63 lakh minutes at list price. ₹1,00,000 / ₹0.38 = 263,158.
  - Doc 08:37's about 45 calls per node means one node nearly fills the default account limit.
  - Doc 10:173 cannot be enforced per number.
- **Proposed ruling:** "Doc 05:25 stays at ₹0.20 per pulse as a budget (list rate ₹0.19). The cost model adds DID rental, optional HA rental, transfer-leg billing and the Enterprise floor. Doc 10:173 is treated as an internal safeguard, not a vendor limit; the real limit is the account-wide concurrency figure. The launch default is 50 concurrent calls, and the system must alert before reaching it because calls above it are rejected, not queued."

---

## Q7. Airtel IQ and Tata Tele as secondary trunks

- **Claim or question:** Doc 02:16, 02:36, 08:14, 12:79-81 name Airtel IQ and Tata Tele; Doc 08:14 uses Airtel IQ as the secondary trunk with `sip:trunk-mum.airteliq.in` (Doc 12:79).
- **What the official source says:**
  - **Tata Tele Business Services SIP Trunk:** "From 20 to 1500 simultaneous calls on a single link." "Dual Last Mile Auto-Failover". "Works with existing PBX and UC platforms." "With 99.5% SLA-backed uptime, dual last mile redundancy, and proactive monitoring." "Available across all NGN circles, including Delhi, Mumbai, Karnataka, among others." The FAQ gives "Minimum 30 channels can be offered with any SIP plan" while the page elsewhere says 20, which is a contradiction. "Yes, 100 free DIDs are included". The page lists plan rentals of ₹250 to ₹850 per month and offers enquiry-based pricing. It does not state eligibility, documents, connectivity type or lead time, and does not mention cloud or hosted deployment.
  - **Tata Smartflo:** the November 2025 changelog says "SIP Trunking is now available under an Alpha Release on Smartflo." "SIP Trunking is currently in Alpha Release with limited availability and requires backend provisioning." It connects "their PBX, SIP Server, or SBC directly with Smartflo using SIP over TCP" and "Supports seamless integration with third-party AI Voice Bot platforms through SIP". "Reach out to your Account Manager to request SIP Trunking access under the Alpha program."
  - **Airtel SIP Trunk:** "Airtel SIP Trunk lets you handle up to 30 simultaneous calls with just one number." The page is dated in its markup (modified 2025-12-04) and states no eligibility, connectivity, documents or lead time. It offers an enquiry form.
  - **Airtel IQ:** "Airtel IQ Cloud Telephony is a comprehensive voice solution that caters to all types of business calls." The features the page lists are hosted ones (click to call, outbound dialer, toll-free, number masking), and the page text contains no mention of SIP or trunking. It does not describe terminating calls on a customer's own SIP endpoint.
  - **Hostname:** no official Airtel page mentions `trunk-mum.airteliq.in`. Doc 12:79 is a placeholder.
  - **Who may buy:** neither Airtel nor TTBS publishes eligibility rules for a company like Arohha.
- **Source URLs and date checked:**
  - https://www.tatatelebusiness.com/voice-services/sip-trunk-services/ (checked 2026-11-08; page undated)
  - https://docs.smartflo.tatatelebusiness.com/changelog/november-2025 (checked 2026-11-08; entry dated November 2025)
  - https://www.airtel.in/b2b/sip-trunk (checked 2026-11-08; markup shows modified 2025-12-04)
  - https://www.airtel.in/b2b/cloud-telephony (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/concepts/carrier-failover (for "Indian telecom regulations tie phone numbers to specific carriers"; checked 2026-11-08)
- **Verdict:** `UNVERIFIABLE` for all of: availability to Arohha, onboarding requirements, lead time, and use as an India secondary trunk. The vendors publish enquiry forms only, and contacting them is outside this brief. Doc 12:79's hostname has no official source. Airtel IQ as a SIP trunk to our endpoint: `UNVERIFIABLE`, not described on its public pages. Smartflo SIP: `CONFIRMED` to exist as Alpha, per the November 2025 changelog, which may be out of date.
- **Impact on the specs:** Doc 08:14's Airtel IQ secondary trunk is a hypothesis. A second carrier also would not protect inbound calls on an existing DID, because the DID belongs to the first carrier (Q5). A real second inbound path would need a second number on the second carrier and owners forwarding to it.
- **Proposed ruling:** "Doc 08:14 and Doc 12:79-81: Airtel IQ and Tata Tele are candidates only, not designed-in. No spec claims a working secondary trunk until a contract, onboarding path and test exist. Any inbound failover design must assume a second number on the second carrier."

---

## Q8. Do current iOS and Android help pages match Doc 04:16-17?

- **Claim or question:** Doc 04:16: `Settings > Apps > Phone > Call Forwarding`. Doc 04:17 and 04:34 assume busy or unanswered forwarding through native settings.
- **What the official source says:**
  - **Apple, iPhone User Guide ("Set up call forwarding on iPhone"; version selector shows iOS 27 and iOS 26; en-IN page):** "Go to the Settings app on your iPhone." "Tap Apps, then tap Phone." "Tap Call Forwarding, then turn on Call Forwarding." "Tap Forward To, enter the number you want to redirect to, then tap Back."
  - **Conditional forwarding on iOS:** "If your carrier supports conditional call forwarding when the line is busy or not in service, contact them for setup information." The Settings path has only a single on-off forwarding toggle.
  - **Apple's warning:** "For your protection, iPhone alerts you and blocks links in messages, email, webpages, or apps that ask you to turn on call forwarding. These links may be used by scammers."
  - **Samsung (official page, Philippines site; the India URL tried returned 404):** "Step 3. Tap 'Settings' and Scroll down to 'Supplementary Services'." "Step 4. Tap call forwarding from SIM1 or SIM2." Options: "Always forward", "Forward when busy", "Forward when unanswered", "Forward when unreachable".
  - **Google Phone app:** no official help page on call forwarding was found. Google's "Change call settings" help page does not mention call forwarding. Google Fi and Google Voice pages are for those services only.
  - **Xiaomi:** official article could not be fetched (HTTP 403); no quote is offered.
  - **Doc 04:14's claim that native settings use IMS `Ut` over XCAP:** no official Apple, Google, Samsung, Jio or Airtel page checked says what transport is used. Jio's own page says "Call forwarding is a handset-dependent feature and is based on the handset compatibility."
- **Source URLs and date checked:**
  - https://support.apple.com/en-in/guide/iphone/iph7405291c4/ios (checked 2026-11-08; shows iOS 27 and iOS 26)
  - https://www.samsung.com/ph/support/mobile-devices/how-to-enable-or-disable-the-call-forwarding-feature-in-your-samsung-galaxy-smartphone/ (checked 2026-11-08)
  - https://support.google.com/phoneapp/answer/2895524 (checked 2026-11-08)
  - https://www.jio.com/help/faq/mobile/services/hd-voice/how-can-i-activate-call-forwarding-service/ (checked 2026-11-08)
- **Verdict:**
  - Doc 04:16's iOS path: `CONFIRMED`.
  - iOS conditional forwarding through native settings: `REFUTED`. iOS has unconditional only; conditional is left to the carrier.
  - Doc 04:17's Samsung path: `CONFIRMED` on Samsung's official page.
  - Doc 04:17's stock Google dialer and Xiaomi paths: `UNVERIFIABLE`.
  - Doc 04:14's XCAP transport claim: `UNVERIFIABLE` from any official page.
- **Impact on the specs:** An iPhone owner using Path A sends every call to Arohha, so the owner's phone never rings unless the carrier's conditional forwarding is set up separately. This contradicts Doc 04:34's "Conditional ... via Native Phone Settings" for iPhone and changes the owner's experience, so the onboarding copy must say so. It also matters for the Doc 08 §2 human bypass, since forwarding all calls can loop back to the owner's number (Q5). Apple's text covers links that themselves ask to turn on forwarding, such as a `tel:` link carrying a forwarding code, and those will be blocked on iPhone. A link that only opens the MyJio or Airtel Thanks app (Doc 01:49, Doc 04:21) is not addressed by Apple's text and needs testing before it ships. Doc 04:18's copy-the-number button is fine because the owner enters the number by hand.
- **Proposed ruling:** "Doc 04:16 stays with the correction that it is unconditional only on iOS. Doc 04:34's conditional claim is limited to Android and carrier apps. No link that itself asks an iPhone user to turn on call forwarding is shipped; opening a carrier app by link is allowed only after testing; iPhone setup uses the copy-number instruction. Doc 04:14's XCAP wording is treated as unverified."

---

## Q9. Official MyJio and Airtel Thanks call-forwarding features

- **Claim or question:** Doc 04:21: "MyJio or Airtel Thanks" deep-link instructions for conditional call forwarding. Doc 04:20's heading is "MyJio & Airtel Thanks Call Manager".
- **What the official source says:**
  - **MyJio (official Jio help FAQ):** "You can activate call forwarding directly from your handset by going to Settings > Call > Advance settings > Call forwarding. Please note that the navigation might differ on different handsets." "You can also activate Call forwarding service from MyJio app": "Go to Profile > Mobile Settings > Service Settings"; "Select Call Forwarding and tap on Voice or Video"; "Choose the call forwarding type and complete SIM verification"; "Enter the 10-digit number to which you want to forward your calls"; "Your call forwarding service will be activated immediately." Notes: "Call forward service is free of cost. However, you need to have an active plan to activate the Call Forward/Divert services." "Call forward/divert can be done to all mobile and landline numbers (except BSNL numbers, own Jio number, and international numbers)."
  - Jio's deactivation FAQ lists codes `*402`, `*404`, `*406`, `*410`, `*413` and the same MyJio route. The types are named there: "Call forwarding Unconditional", "no answer", "busy", "not reachable".
  - **Airtel Thanks (blog articles on airtel.in, no official help page found):** "Launch the Airtel Thanks App on your smartphone." Look for "the call forwarding options within the call settings menu". Another Airtel blog article says to go to the "'Manage Services' or 'Call Settings' section" and lists types "when your phone is busy, unanswered, or unreachable".
  - **"Call Manager":** Airtel's blog article titled "How to activate Call Manager on Smartphone" describes a call-alert feature that tells you when "the other person has come online". It is not a forwarding feature.
- **Source URLs and date checked:**
  - https://www.jio.com/help/faq/mobile/services/hd-voice/how-can-i-activate-call-forwarding-service/ (checked 2026-11-08)
  - https://www.jio.com/help/faq/mobile/services/hd-voice/how-can-i-deactivate-call-forwarding-service/ (checked 2026-11-08)
  - https://www.airtel.in/blog/airtel-app/activate-and-deactivate-call-forwarding-in-airtel/ (blog; checked 2026-11-08; page shows April 2, 2024 and May 22, 2026)
  - https://www.airtel.in/blog/airtel-app/divert-calls-in-airtel/ (blog; checked 2026-11-08; page shows April 3, 2024 and May 22, 2026)
  - https://www.airtel.in/blog/airtel-app/how-to-activate-call-manager-on-smartphone/ (blog; checked 2026-11-08; modified 2026-05-21)
- **Verdict:**
  - MyJio call forwarding: `CONFIRMED`, with an official help page.
  - Airtel Thanks call forwarding through an official help page: `UNVERIFIABLE`. Only Airtel-owned blog articles exist, with loose menu names.
  - "Airtel Thanks Call Manager" as a forwarding feature: `REFUTED`.
- **Impact on the specs:** Doc 04:20-21 must not name "Call Manager". Airtel instructions must not depend on exact menu names until tested. On Jio, forwarding to BSNL numbers is excluded, so a DID on BSNL would not work. MyJio asks for "the 10-digit number", while Plivo's India KYC page says a landline needs `+91` or `0`, and `8012345678` "Fails" as a mobile-style number. Forwarding to an 080 or 040 DID through MyJio therefore needs a real test.
- **Proposed ruling:** "Doc 04:20-21: remove 'Call Manager'. MyJio remains a documented path. Airtel Thanks instructions are kept generic and marked untested until the Doc 04 §3 matrix runs. The matrix adds forwarding to a Plivo landline DID through the MyJio 10-digit field."

---

## Q10. Is the original called number preserved across carriers?

- **Claim or question:** Doc 04:41-45 assumes the carrier attaches `Diversion` when forwarding to a DID on another carrier. Brief Q10.
- **What the official source says:** No official TRAI, DoT or carrier document found states what Indian operators actually carry for the original called number when a forwarded call crosses to another carrier's landline or DID. Plivo's closest statement is on its Voice API `ForwardedFrom`: "Carrier-dependent". TEC publishes adoptions of 3GPP standards on call forwarding (TS 23.082) and on interworking (TS 29.235), and a national SIP standard, but they describe what the protocols can carry, not what Indian operators do on their interconnects. These PDFs could not be converted to text here, so no quote is offered from them. TEC's IP interconnect study paper URL returned 404.
- **Source URLs and date checked:**
  - https://www.plivo.com/docs/voice/xml/overview (`ForwardedFrom`; checked 2026-11-08)
  - https://tec.gov.in/pdf/3gpp/TSDSI_Doc_1657/rel18/TS-29.235%20V1.0.0.pdf (located, not readable; checked 2026-11-08)
- **Verdict:** `UNVERIFIABLE`. Only real SIM tests can answer this, which is what Doc 04 §3 requires anyway.
- **Impact on the specs:** Doc 04:43-45's step 4 is an assumption. The Doc 04 §3 matrix must include forwards that land on a Plivo DID, not only forwards observed elsewhere, and record which carrier's mobile network produced which header. SC-042 applies: no product copy may claim universal support.
- **Proposed ruling:** "Doc 04:41-45 is recorded as a hypothesis. The Doc 04 §3 matrix runs through Plivo DIDs and logs the raw INVITE for every operator and path."

---

## Q11. Lead times

- **Claim or question:** Realistic official lead times for an Indian SIP trunk, DIDs and 1600-series allocation. Doc 04:26 says "3 seconds".
- **What the official source says:**

  | Item | Plivo's estimate | Source |
  | :--- | :--- | :--- |
  | SIP trunk | "you can provision SIP trunks instantly using our console" | SIP Trunking Quickstart |
  | KYC for 080/022 | "review is automated — you receive an acceptance or rejection typically within 5 minutes" | India Number KYC |
  | 140-series | Total "**~5–10 business days**": Tata DLT registration 2–3, number and NOC 1–2 after the declaration, Voice Header 1–2, Voice Template 1 (business days) | 140-Series Numbers |
  | 160-series | Total "**~7–14 business days**": Tata DLT 2–3, number and NOC 1–2, Voice Header 3–5, Voice Template 1–2 (business days); BFSI only | 160-Series Numbers |
  | Porting | "Available for US and Canada numbers only; the process takes up to 4 weeks." | Number Porting |
  | Airtel, Tata trunks | Not published | Q7 sources |

  Cross-check with P0-V5: `engineering/vendor-check/05-regulatory.md` was not in this worktree when this report was written, so there was no finding to cross-check. One item is flagged for it: TRAI's Directions page lists "Direction on Allocation and operationalization of 1601 numbering series for Service and Transactional Voice Calls" dated 10/08/2026, covering entities outside BFSI and Government. The PDF is a scanned image and could not be read here, so its eligibility rules are not confirmed. Plivo's pages do not offer a 1601 series.
- **Source URLs and date checked:**
  - https://www.plivo.com/docs/sip-trunking (checked 2026-11-08)
  - https://www.plivo.com/docs/numbers/rent-india-numbers (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/concepts/140-series-provisioning (checked 2026-11-08)
  - https://www.plivo.com/docs/voice/concepts/160-series-provisioning (checked 2026-11-08)
  - https://www.plivo.com/docs/numbers/number-porting (checked 2026-11-08)
  - https://www.trai.gov.in/release-publication/directions (listing read; checked 2026-11-08)
  - https://www.trai.gov.in/sites/default/files/2026-08/Direction_10082026.pdf (scanned, not readable; checked 2026-11-08)
- **Verdict:** Plivo's estimates are `CONFIRMED` as published estimates, not measured. Airtel and Tata lead times: `UNVERIFIABLE`.
- **Impact on the specs:** Doc 04:26's 3 seconds is not achievable for a first-time tenant (Q3). Plan KYC lead time into onboarding and into Sprint 2. Budget the Tata DLT path for any outbound 140-series use.
- **Proposed ruling:** "Published lead times above are vendor estimates. Sprint 2 planning uses them and records actual timings. Doc 04:26's 3 seconds is removed."

---

## What could not be verified (and what to do)

| Item | Why | How to close it |
| :--- | :--- | :--- |
| Whether `Diversion` or `History-Info` reach our INVITE on a Zentrunk inbound trunk | Plivo documents neither pass-through nor stripping | Real forwarded calls to a rented Plivo DID on the SIM matrix, reading the raw INVITE (LiveKit `SIP_ALL_HEADERS` or `lk.sip.GetRemoteHeaders`) and Plivo's debug PCAP. Founder approval needed. |
| Whether `ForwardedFrom` is populated on Indian carriers | "Carrier-dependent" | Same test run against a Voice API application |
| Whether the header reaches LiveKit before the tenant lookup in Doc 04:54 | Attribute mapping is asynchronous | Sprint 2 spike with P0-V3 |
| What Plivo does if Mumbai is down for an India data region account | Not documented | Written answer from Plivo |
| How Plivo decides an endpoint is "in India"; behaviour with self-hosted LiveKit on an Indian IP | Not documented | Written answer from Plivo, then a test call watching for 4590 |
| Fallback URI trigger conditions and timeout value | Not documented | Test with a deliberately unresponsive primary, measuring failover time |
| Whether Plivo follows a 3xx from our origination URI | Not documented | Test |
| Where Plivo stores India call logs and any recordings | Plivo's "data region" does not address storage; sub-processor page lists USA | Written answer from Plivo; Compliance decides (P0-V5) |
| Whether 040, 011 and 044 numbers are available | Number search needs a signed-in account | Founder checks the console |
| Which document set Plivo requires for KYC (one document, or registration plus GST) | Plivo's pages disagree | Plivo support, or a real application |
| Whether Plivo classes Arohha as a Reseller | My reading of its definitions | Written answer from Plivo |
| Whether the Airtel and Tata routes are available to us, on what terms | Pages are enquiry-only | Founder or an account manager contacts Airtel and TTBS |
| What Indian carriers do with the original called number | No official source found | Doc 04 §3 SIM matrix |
| TRAI 1601 Direction's eligibility rules | Scanned PDF, not readable here | P0-V5 with OCR |

## Items for the founder

1. **Check the data region of the active Plivo account.** It must be India, and it cannot be changed. Creating a new India organization under the same login is possible, per Plivo's page.
2. **Approve or decline the forwarded-call tests.** They need a rented number and real calls, which Standing Rule 5 says only you can approve, and they are the only way to settle Q4 and Q10.
3. **Decide on the Enterprise plan** when capacity above 50 concurrent calls is needed, from ₹1,00,000/month per Plivo's plans page.
4. **Confirm where the company is registered.** Plivo accepts 140-series numbers only when the telemarketer entity is registered in Mumbai or Karnataka.
5. **Ask Plivo in writing** (this report could not, by its rules) about `Diversion` pass-through on Zentrunk, India data storage for logs, Mumbai failover, and whether Arohha is a Reseller.

---

## Plain statement: can the Doc 04 §2 shared-DID design work, and what is the fallback

**Can the Doc 04 §2 shared-DID Diversion design work on Plivo as documented? Unknown until tested.**

Plivo's documentation does not say that `Diversion` or `History-Info` reach a customer's SIP endpoint on an inbound trunk, and does not say that they are stripped. Plivo does not document any `X-PH-*` header carrying the original called number. The only forwarding indicator it documents is `ForwardedFrom`, on the Voice API path rather than SIP trunking, and Plivo itself marks it "Carrier-dependent". What Indian carriers send across the forwarding interconnect is not documented by anyone, so real forwarded calls from Jio, Airtel, Vi and BSNL SIMs to a Plivo DID must decide this.

**The fallback design that applies is the dedicated one-to-one DID:** each tenant gets its own Plivo landline DID, and routing uses the called number (the SIP `To`, exposed in LiveKit as `sip.trunkPhoneNumber`), which needs no carrier header at all. It costs ₹200 per month per tenant at list price, requires the tenant's KYC if Plivo treats us as a Reseller, and is the launch design until the tests prove the shared-DID path. `Diversion` and `History-Info` remain in the parser only for tenants and carriers where the SIM matrix has proven the header arrives.
