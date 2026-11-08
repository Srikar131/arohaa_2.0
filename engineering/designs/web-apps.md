# Design: customer-web and superadmin-web

**Goal.** The 7 customer pages and 7 internal pages in Doc 09, as thin clients over the API gateway.

**Constraints.** Next.js 15, React 19, strict TypeScript. No placeholder pages. Only measured numbers are shown (SC-005, SC-100). USSD stays hidden (FR-04). iPhone forwarding described as it really is (SC-177). Web API contracts are frozen before UI work (S3-06).

**Design.** Two separate apps on separate domains, because the internal console has a different threat model. Server components fetch from the API gateway with the session's identity. Live views use server-sent events from the gateway. Internal pages require a super-admin role, and every sensitive action writes an audit row (SC-039).

**Rejected alternatives.** One app with role-based routes: one bug would expose internal pages. Direct database access from Next.js: bypasses the API contract and tenant setting.

**Failure modes.** Gateway down: an honest error state, never stale numbers shown as live. A metric not yet measured: shown as not available.

**Test plan.** Component and page tests (vitest). End-to-end flows against the local stack and mocks. Role checks on every internal page.

**Rollback.** Stateless deploys.
