# ADR-004: Telephony and tenant routing

**Status:** Accepted (Chief Architect). The carrier path is unproven until real calls are approved.

**Decision.** Plivo Zentrunk is the primary trunk (FR-07). A dedicated DID per tenant, routed on the called number, is the default (SC-173). It needs no carrier headers. Shared-DID routing on `Diversion` and `History-Info` is built and used only where the onboarding loopback proves the header arrives. Tenant resolution runs in the worker, before the call is answered (SC-155). Headers are trusted only from allow-listed trunks (SC-072).

**Rejected.** Shared DID as the default, as Doc 04 §2 specified, because Plivo documents neither header and only real forwarded calls can prove it. A front SIP proxy, unless experiment E-01 shows LiveKit's header exposure does not work.

**Consequences.** ₹200 per month per dedicated DID at list price. Which city codes are available decides early customer rollout (SC-172). Inbound depends on one carrier (SC-176).
