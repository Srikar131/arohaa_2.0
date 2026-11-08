# P0-V1: LLM and Vertex AI vendor check

**Owner:** Role 02 (Senior AI Engineer)
**Brief:** `engineering/briefs/P0-V1-llm-vertex.md`
**Sources:** official Google Cloud documentation, terms and pricing pages only, all fetched on **2026-11-08**.
**Nothing here was measured.** This is a documentation check. No credentials were used and no API call was made. Every latency, capacity and cost figure below is either a direct quote from Google or arithmetic on Google's listed prices, and is marked as such. The real tests are the Phase 0 benchmark (FR-11).

**Naming.** Google has renamed Vertex AI to "Gemini Enterprise Agent Platform" (the docs say "Agent Platform" for short). The `cloud.google.com/vertex-ai/...` documentation URLs now redirect to `docs.cloud.google.com/gemini-enterprise-agent-platform/...`. The API hosts in the current samples are unchanged (`https://{region}-aiplatform.googleapis.com/v1/projects/{project}/locations/{region}/publishers/google/models/{model}:generateContent`). Source: https://docs.cloud.google.com/gemini-enterprise-agent-platform/vertex-ai-name-changes (checked 2026-11-08). This report keeps the spec's term "Vertex AI" where it refers to the spec.

---

## Summary in plain language

1. **The two models the specs depend on are past their published retirement date.** `gemini-2.5-flash` and `gemini-2.5-pro` both show **October 20, 2026**. Today is 19 days past that. Whether calls still work is not stated. Neither is a valid design target, and `gemini-2.5-pro` is not listed for `asia-south1` on Google's current pages in any case.
2. **Only two active Gemini models are available in India: `gemini-3.5-flash` and `gemini-3.5-flash-lite`.** Both are GA with retirement "2027 or later". Every newer Flash (3.6, 3.7, 3.8) is global, `us` or `eu` only, and the active Pro and Argon models (`gemini-3.1-pro-preview`, `gemini-4-argon`) are also outside India.
3. **`asia-south2` (Delhi) is not listed for any Gemini model on any Google page.** Doc 08:16's Tier-1 failover and Doc 12:93's fallback location have nothing to fail over to.
4. **India processing is documented, but it is conditional, and this is the most important finding.** The data residency table ticks India (`asia-south1`) for both active Flash models. However, Google's capability table lists only **Single Zone Provisioned Throughput** and **Batch** as consumption options with a localized ML-processing commitment on regional endpoints outside the US and EU. Standard PayGo, Priority PayGo, Flex PayGo and regular Provisioned Throughput are all marked not supported there. The model pages also list Standard PayGo for these two models only on global, `us` and `eu`. So the plain pay-per-token path that Doc 05 and FR-11 assume has **no documented India commitment**, and whether it is accepted in `asia-south1` at all is **unverifiable from the docs**.
5. **Global endpoint, Grounding with Google Search or Maps, and RAG Engine all break India residency.** Google's own advice for 429 errors is to move to the global endpoint, which FR-02 forbids.
6. **There is no such thing as "warm in VRAM" or `WARM_PINNED`.** Implicit caching is automatic, free of storage charges, best-effort and evicted under memory pressure. Explicit caching is a stored object with a time limit you control and an hourly storage price. Read discount is 90% on both. Minimum size is 4,096 tokens for 3.5 Flash and 3.5 Flash-Lite.
7. **The JSON header followed by plain speech (Doc 03:122) works only as a prompted plain-text convention.** The API will not enforce it. `responseSchema` forces the whole response to be JSON, so it cannot coexist with this format.
8. **Thinking can be set to minimum on both India candidates** through `thinkingConfig.thinkingLevel: "MINIMAL"`. 3.5 Flash-Lite defaults to `MINIMAL`; 3.5 Flash defaults to `MEDIUM` and must be set explicitly. Google publishes no TTFT figures for any model or region, so Doc 02:19's 190 ms has no vendor support.
9. **Prices:** `gemini-3.5-flash-lite` non-global is $0.33 input, $0.033 cached, $2.75 output per million tokens. `gemini-3.5-flash` non-global is $1.65, $0.165 and $9.90. There is no India-specific price; non-global (which covers `asia-south1`) is a flat 10% above global.
10. **Capacity:** Google publishes no regional capacity number for `asia-south1`. Provisioned Throughput in `asia-south1` is Single Zone only, sold through a Google account representative, minimum 1 GSU and 1 week, which is about **$1,319** at listed rates. That needs the founder's approval and is far outside the FR-11 test budget.
11. **Ingestion:** no active Pro-class model is available in `asia-south1`. The India ingestion candidates are 3.5 Flash and 3.5 Flash-Lite, which accept PDF, image and audio.

**Decision needed from the founder (money and law, so outside the Chief Architect's authority):** whether to buy Single Zone Provisioned Throughput for production, because that is the only documented online path with an India ML-processing commitment. See Q3, Q7 and the open items.

---

## How this check was done

Each page was fetched directly. The decisive pages (Model versions, Deployments and endpoints, Data residency, Supported capabilities, Single Zone Provisioned Throughput, the model pages, Zero data retention, Abuse monitoring, Context caching overview, Thinking, Standard PayGo, the Provisioned Throughput pages and the Gemini tables of the pricing page) were read in full. Very long pages that are mostly SDK samples (Grounding with Google Search, Request-response logging, Create and Update context cache, Audio, Image and Document understanding) were read through targeted extraction of the sections that matter here. The support-matrix tables are made of icons that do not survive automatic summarisation, so the Mumbai column of the deployment table, the India column of the data residency table and the regional capability table were each confirmed against the raw HTML markup. Page last-updated dates are given where the page shows one. All checks were made on 2026-11-08. No account, credential or paid action was involved.

---

## Q1. Are `gemini-2.5-flash` and `gemini-2.5-pro` still active?

- **Claim:** Docs 01:29, 02:19, 03:122, 08:16 and 12:94-95 use `gemini-2.5-flash` as the live model and `gemini-2.5-pro` for ingestion.
- **What the official source says** (Model versions and lifecycle, section "Latest available models", last updated 2026-11-07 UTC):

  | Model ID | Release date | Retirement date | Replacement model ID |
  | :--- | :--- | :--- | :--- |
  | `gemini-2.5-pro` | June 17, 2025 | October 20, 2026 | `gemini-3.8-flash` or `gemini-3.5-flash` |
  | `gemini-2.5-flash` | June 17, 2025 | October 20, 2026 | `gemini-3.8-flash` or `gemini-3.5-flash-lite` |
  | `gemini-2.5-flash-lite` | July 22, 2025 | October 20, 2026 | `gemini-3.8-flash` or `gemini-3.5-flash-lite` or Gemma 4 |

  The lifecycle page also says: "While retirement timelines may be extended, they won't be moved to an earlier date than what is listed."
  The 2.5 Flash and 2.5 Pro model pages carry the banner: "Important: This model is being retired on October 20th, 2026. See Migrate to latest Gemini models for recommended replacement models."
  **A documentation inconsistency to record:** as of the 2026-11-07 update, these three models are still listed under "Latest available models" and are not in the page's "Retired models" table, even though the date has passed. The model pages' footnote says only that "Models may remain accessible through the Gemini API after these dates have passed", and adds that "The Gemini API is not a Google Cloud offering and is subject to its own terms of service." That path is outside Google Cloud's data residency terms and is not an option under FR-02.
- **Source URL and date checked:**
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/model-versions (checked 2026-11-08; page updated 2026-11-07 UTC)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/2-5-flash (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/2-5-pro (checked 2026-11-08)
- **Verdict:** `CHANGED`. The specs treat both as live models. The published retirement date has passed (19 days before this check). Whether API calls still succeed today is `UNVERIFIABLE` from documentation, because the page has not moved them to the retired list and nothing states what happens to live calls now.
- **Impact on the specs:** Docs 01:29, 02:19, 02:62, 03:122, 05:27, 08:16 and 12:94-95 name models that cannot be a production target. Doc 03:122 and Doc 02:62's control header must be re-validated on the new model.
- **Proposed ruling:** "Docs 01:29, 02:19, 02:62, 03:122, 05:27, 08:16, 12:94-95: replace `gemini-2.5-flash` and `gemini-2.5-pro`. Models are pinned only in the decision record after the Phase 0 benchmark. `gemini-2.5-*` are not design targets."

---

## Q2. Every active Gemini Flash, Flash-Lite and Pro model

- **Claim:** Docs 01:29, 02:19, 12:94-95 assume `gemini-2.5-flash`, `gemini-2.5-pro` and Mumbai availability.
- **What the official source says:** see the table below, built from the lifecycle page, each model's own page, the Deployments and endpoints page (the "Mumbai (asia-south1)" column of the Asia Pacific table, confirmed in the raw HTML) and the Data residency page (the "India (asia-south1)" column).

  The Asia Pacific table has columns for Mumbai, Singapore, Hong Kong, Taiwan, Tokyo, Sydney and Seoul. **There is no Delhi column for any Google model.** The page is explicit that an endpoint is not a residency promise: "Important: Endpoints don't guarantee data residency or in-region ML processing."

| Model ID | Class | Stage | Release | Retirement | `asia-south1` regional endpoint | `asia-south2` | India ML processing listed (Data residency page) | Flags |
| :--- | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| `gemini-3.5-flash-lite` | Flash-Lite | GA | 2026-07-21 | 2027-07-21 or later | YES | NO | YES | Also global, `us`, `eu`. Model page lists Standard PayGo only on global, `us`, `eu`. Provisioned Throughput row lists `asia-south1`. |
| `gemini-3.5-flash` | Flash | GA | 2026-05-19 | 2027-05-19 or later | YES | NO | YES | Also global, `us`, `eu`, `northamerica-northeast1`, `europe-west2`, `europe-west3`, `asia-northeast1`, `asia-southeast1`, `australia-southeast1`. Standard PayGo row: global, `us`, `eu` only. Provisioned Throughput in `asia-south1` is Single Zone only (see Q7). |
| `gemini-2.5-flash` | Flash | GA | 2025-06-17 | 2026-10-20 (date passed) | YES | NO | YES, for the 128k-context row only; the 1M-context row is NOT ticked for India | Not a design target (Q1). |
| `gemini-2.5-flash-lite` | Flash-Lite | GA | 2025-07-22 | 2026-10-20 (date passed) | NO | NO | NO | Global, US regions, Europe regions only. |
| `gemini-2.5-pro` | Pro | GA | 2025-06-17 | 2026-10-20 (date passed) | NO | NO | NO | Global, US, Canada, Europe, `asia-northeast1` (Tokyo) only. |
| `gemini-3.8-flash` | Flash | GA | 2026-09-02 | 2027-09-02 or later | NO | NO | NO | Global, `us`, `eu` only. |
| `gemini-3.7-flash` | Flash | GA (short-availability table) | 2026-08-13 | 2027-01-28 | NO | NO | NO | Global, `us`, `eu` only. |
| `gemini-3.6-flash` | Flash | GA (short-availability table) | 2026-07-21 | 2026-11-19 | NO | NO | NO | Global, `us`, `eu` only. Retires in 11 days. |
| `gemini-3.1-flash-lite` | Flash-Lite | GA | 2026-05-07 | 2027-05-07 or later | NO | NO | NO | Global, `us`, `eu` only. |
| `gemini-3.1-pro-preview` | Pro | **PREVIEW** | 2026-02-19 | none published | NO | NO | NO | **Global-endpoint-only preview.** Security controls not supported for preview models. Also `gemini-3.1-pro-preview-customtools` (2026-02-23). |
| `gemini-3-flash-preview` | Flash | **PREVIEW** | 2025-12-17 | none published | NO | NO | NO | **Global-endpoint-only preview.** |
| `gemini-4-argon` | Frontier (billed in the "Gemini Pro and Argon" family) | GA | 2026-10-13 | 2027-10-13 or later | NO | NO | NO | Global, `us`, `eu`, `europe-west2`, `asia-southeast1` (Singapore). Does not support MINIMAL thinking or explicit caching. |

Not included because they are not general text candidates: `gemini-3.8-flash-cyber` and `gemini-4-argon-cyber-permissive` (security variants, the latter allowlist only), and the Live API models `gemini-3.8-live` and `gemini-live-2.5-flash-native-audio` (Google's capability table marks Gemini Live API as not supported for ML processing on regional endpoints outside the US and EU; the 2.5 Live model retires 2026-12-13).

- **Source URL and date checked:**
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/model-versions (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/resources/locations (checked 2026-11-08; page updated 2026-11-07 UTC)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/resources/data-residency (checked 2026-11-08; page updated 2026-11-07 UTC)
  - Model pages under https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/ : `3-5-flash`, `3-5-flash-lite`, `2-5-flash`, `2-5-flash-lite`, `2-5-pro`, `3-8-flash`, `3-7-flash`, `3-6-flash`, `3-1-flash-lite`, `3-1-pro`, `3-flash`, `4-argon` (each checked 2026-11-08; each updated 2026-11-07 UTC)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/security-controls (checked 2026-11-08)
- **Verdict:** `CHANGED`. The candidate set in the specs no longer exists as written. As of today, the active models with India listed are exactly two: `gemini-3.5-flash` and `gemini-3.5-flash-lite`.
- **Impact on the specs:** `GEMINI_PRIMARY_MODEL` and `GEMINI_INGESTION_MODEL` (Doc 12:94-95, `.env.example:54-55`) must be chosen from these two or an India-hosted alternative outside this brief. The Gemini 3 family also changes behaviour: `thinking_level` replaces `thinking_budget`; on 3.5 Flash-Lite custom sampling parameters are ignored and frequency or presence penalties return an error (see Q5).
- **Proposed ruling:** "Primary LLM candidates for India are limited to `gemini-3.5-flash` and `gemini-3.5-flash-lite` until Google's Deployments and Data residency pages say otherwise. Every other Gemini model is excluded from live-call use, global-only and preview models included, because they are outside FR-02."

---

## Q3. Does ML processing stay in India?

- **Claim:** Docs 06:84, 08:4, 08:10 and FR-02 require all inference and prompts to stay physically in India on primary and failover paths. Doc 08:16 and Doc 12:93 name `asia-south2` (Delhi) as a failover.

### What the official sources say

**(a) India is listed for the active Flash models.** The Data residency page's "Supported models" table has an "India (asia-south1)" column. Ticked: `gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gemini-2.5-flash` (128k context row only), and `text-embedding-005`. Not ticked: every other Gemini model, including 2.5 Pro, 3.1 Flash-Lite, 3.6, 3.7, 3.8 Flash and 4 Argon. The 3.5 Flash, 3.5 Flash-Lite and 2.5 Flash model pages each have a matching "ML processing" row that lists `asia-south1`. The page explains: "ML processing is the method by which data is processed such that it produces model weights (tuning & training) or applies the model to the data for model inference. The geographic location of this processing is determined by your choice of endpoint", and "Locational endpoints: These endpoints (like us-central1, europe-west1) ensure that ML processing remains entirely within the broader multi-regional or country jurisdiction associated with that region".

**(b) But the commitment is conditional on consumption option.** The Supported capabilities page says: "Guaranteed support: The capabilities listed in the following sections are guaranteed to have ML processing support within the specified regional or jurisdictional boundary. Non-Listed capabilities: If a capability is not explicitly listed, ML processing is not guaranteed to occur in a specific location." Its table for "Standard regional endpoints (outside US and EU)" reads (confirmed in raw HTML):

| Capability or consumption option | Standard regional endpoints (outside US and EU) |
| :--- | :---: |
| Context caching | Supported |
| Controllable parameters, Chat completions, Function calling, Long context, Structured output, System instructions, Thinking budget (the table's term; Gemini 3 models use `thinking_level`), Code execution | Supported |
| Count tokens | Not supported |
| Gemini Live API | Not supported |
| Grounding with Agent Platform Search | Not supported |
| Grounding with Google Search | Not supported |
| Model tuning | Not supported |
| RAG Engine | Not supported |
| Thought summaries | Not supported |
| Batch inference | Supported |
| Standard PayGo (without usage tiers) | **Not supported** |
| Standard PayGo with Usage Tiers | Not supported |
| Priority PayGo | Not supported |
| Flex PayGo | Not supported |
| Provisioned Throughput | Not supported |
| **Single Zone PT (SZPT)** | **Supported** |

The page introduces this table as covering "the availability of different model capabilities across locational endpoints and jurisdictional multi-region endpoints", so "Not supported" may mean an option is simply unavailable on those endpoints, or available without a commitment. The docs do not settle which, and either reading rules out relying on it for FR-02.

And the Single Zone page says: "Single Zone Provisioned Throughput supports in-region ML processing: All requests are processed in the purchased region, including traffic that exceeds your purchased amount of throughput. This traffic is billed at the pay-as-you-go rate using buffer capacity in the region."

The 3.5 Flash and 3.5 Flash-Lite model pages have a "Standard PayGo" row listing only `global` and the `us` and `eu` multi-regions, with no `asia-south1`, and the 3.5 Flash page says: "In asia-northeast1, asia-south1, asia-southeast1, australia-southeast1, and europe-west2, only Single Zone Provisioned Throughput is supported."

**(c) Contract wording.** The Service Specific Terms, section 16 "AI/ML Data Location", says: "Customer may configure the Services listed at https://cloud.google.com/terms/data-residency to (a) store Customer Data at rest and (b) perform machine learning processing of Customer Data by the Service, in each case in a specific Multi-Region, and Google will perform (a) and (b) only in that Multi-Region." The data residency terms page lists "Generative AI on Gemini Enterprise Agent Platform (only for models listed in the 'ML processing' section of the Generative AI on Gemini Enterprise Agent Platform documentation and excluding Grounding with Google Search, Web Grounding for Enterprise, Grounding with Google Maps, and RAG Engine)". The contract clause speaks of a "Multi-Region". `asia-south1` is a Region. The documentation's ML processing list does include it, but the contract text does not plainly say a single-Region commitment exists for in-use processing. Founder or counsel should get this confirmed in writing by Google. The at-rest term is clearer: for listed services, "Google will store Customer Data for that Service at rest only within the selected Region or Multi-Region" and may replicate only "within the country of the selected Region".

**(d) Delhi.** `asia-south2` does not appear on the Deployments and endpoints page or the Data residency page for any Google model. It appears only on the general Agent Platform location list (https://docs.cloud.google.com/gemini-enterprise-agent-platform/machine-learning/general/locations), which covers non-generative platform services and does not list Gemini.

**(e) What moves data out of region.**

| Item | What the source says | Result for India |
| :--- | :--- | :--- |
| Global endpoint | "Requests submitted to a global endpoint may be processed in any Google Cloud location around the world, and therefore don't provide any data residency guarantees." Also: "Don't use the global endpoint if you have ML processing requirements". | Leaves India. Never use. |
| Grounding with Google Search | Listed Not supported for ML-processing commitment on every endpoint type. Excluded from the contract's residency scope. Retention: "Google collects and stores logs ... for up to three (3) days ... There is no way to disable the storage of this information if you use Grounding with Google Search." | Do not use. |
| Grounding with Google Maps | Excluded from residency scope. Prompts and outputs stored 30 days with no way to disable. | Do not use. |
| RAG Engine | Data residency "NO" on the 2.5 model pages and the Security controls page; not supported on any endpoint type in the capability table; excluded from the contract's residency scope. | Do not use. |
| Implicit caching, in-memory | "It's processed in the region that serves the request." Stored in memory only, scoped to the project, deleted no later than 24 hours. | Stays in India when calling `asia-south1`. |
| Implicit caching, durable tier | Only for `gemini-4-argon`, `gemini-4-argon-cyber-permissive`, `gemini-3.8-flash`, `gemini-3.8-flash-cyber`. Stays in location on regional endpoints. | Not applicable to 3.5 Flash or 3.5 Flash-Lite. |
| Explicit caching | "The cached content is stored in the region where you make the request to create the cache." | Stays in India if created in `asia-south1`. |
| Abuse monitoring | For non-frontier Google models, prompts are logged only if classifiers flag activity; "stored securely for up to 90 days in the same region or multi-region selected by the customer for their project and adheres to Google Cloud assurances, such as Data Residency". "Only customers whose use of Google Cloud is governed by the Google Cloud Platform Terms of Service" are in scope; "customers with a Google Cloud Master Agreement are exempt". | Stays in region. Whether Arohha is exempt depends on the founder's GCP agreement (unknown). |
| Request-response logging | "This feature is disabled by default" (Zero Data Retention page); when enabled it writes to a BigQuery table you specify. | Keep off. If ever enabled, the dataset must be in India. |
| Interactions API `store` | "If you do not specify a value for store, it defaults to true for all models." | Use `generateContent` or `streamGenerateContent` only. Do not use the Interactions API. |
| Count tokens, Thought summaries | Not supported for ML-processing commitment on regional endpoints outside US and EU. | Do not send real caller content to `countTokens`. Do not request thought summaries (`includeThoughts`). Use `usageMetadata` from responses. |

**How to turn things off (exact controls).**
- Implicit caching (project-wide, and "applies to all Google Cloud regions"): `PATCH https://us-central1-aiplatform.googleapis.com/v1/projects/PROJECT_ID/cacheConfig` with `{"name": "projects/PROJECT_ID/cacheConfig", "disableCache": true}`. Verify with `GET` on the same path. Note: this control's sample endpoint is `us-central1`, but it changes a project-level setting and sends no prompt content; it should still be recorded as a control-plane call outside India.
- Durable caching off, in-memory kept: same `PATCH` with `"disableCache": false, "retentionConfig": {"retentionType": "EPHEMERAL"}`. Not needed for 3.5 Flash or Flash-Lite, which have no durable tier.
- Request-response logging: leave at the default disabled state; confirm with `fetchPublisherModelConfig` on the `asia-south1` model resource.
- Abuse monitoring: no customer toggle is documented on these pages. The documented exemption is a Google Cloud Master Agreement. This is a founder and legal item.
- Grounding: never enable the Grounding with Google Search or Google Maps tools in any request. Google documents organization policy constraints for disabling unsupported capabilities (linked from the Supported capabilities page).

- **Source URL and date checked:**
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/resources/data-residency (checked 2026-11-08; updated 2026-11-07 UTC)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/resources/supported-capabilities (checked 2026-11-08; updated 2026-11-07 UTC)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/resources/locations (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/3-5-flash and `.../3-5-flash-lite` (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/provisioned-throughput/szpt (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/resources/zero-data-retention (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/abuse-monitoring (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/capabilities/request-response-logging (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/context-cache/context-cache-create (checked 2026-11-08)
  - https://cloud.google.com/terms/service-terms (section 16 and General Service Terms section 1; checked 2026-11-08; page undated)
  - https://cloud.google.com/terms/data-residency (checked 2026-11-08; page undated)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/machine-learning/general/locations (checked 2026-11-08)
- **Verdict:**
  - India ML processing for the active Flash models via `asia-south1`: `CONFIRMED` for Single Zone Provisioned Throughput and Batch only. For on-demand PayGo it is `UNVERIFIABLE`: the capability table marks it not supported for localized processing, and the docs do not say what happens to such a request.
  - `asia-south2` on the processing list: `REFUTED`. It is not on the list for any Gemini model.
  - Whether anything moves prompts out of region: `CONFIRMED`, as tabulated above. Global endpoint and grounding do; caching and abuse logging do not.
- **Impact on the specs:** FR-02 cannot be met by "call `asia-south1` on pay-as-you-go" as Docs 02, 05 and 08 and FR-11 assume, unless Google confirms it. Doc 08:16's Tier-1 fallback is impossible. Doc 08:4, Doc 12:93 and `.env.example:53` must drop `asia-south2` for LLM use. The global endpoint must be blocked in code and by organization policy.
- **Proposed ruling:** "(1) No Gemini inference request may use the global endpoint or any multi-region endpoint; a build-time check enforces `asia-south1` hostnames for inference. (2) Grounding, RAG Engine, Live API, request-response logging, thought summaries, `countTokens` with caller content and the Interactions API are prohibited on live-call paths. (3) `asia-south2` is removed from Docs 08:4, 08:16 and 12:93 and from `.env.example:53` for LLM purposes. (4) Production use of Gemini is blocked until either Google confirms in writing that on-demand requests to `asia-south1` are ML-processed in India, or the founder approves Single Zone Provisioned Throughput."

---

## Q4. Context caching

- **Claim:** Doc 02:19: "Pinned Context Prefix-Caching (Fact-Graph stays warm in VRAM)". Doc 09:51 shows `WARM_PINNED`. Doc 03:30-32 stores `gemini_cache_name` and `cache_expires_at`.

- **What the official source says:**

| Item | `gemini-3.5-flash` | `gemini-3.5-flash-lite` | `gemini-2.5-flash` (control only, past retirement date) |
| :--- | :--- | :--- | :--- |
| Implicit caching (in-memory) | Yes | Yes | Yes |
| Durable implicit tier | No | No | No |
| Explicit caching | Yes | Yes | Yes |
| Supported on regional endpoints outside US and EU | Yes (Context caching row) | Yes | Yes |
| Minimum cacheable size | 4,096 tokens | 4,096 tokens | 2,048 tokens |
| Read discount | 90%, implicit and explicit | 90%, implicit and explicit | 90%, implicit and explicit |
| Cached input price | $0.165 / 1M (non-global) | $0.033 / 1M (non-global) | $0.03 / 1M (audio $0.10; no region split listed) |
| Explicit storage price | $1.00 / 1M tokens per hour | $1.00 / 1M tokens per hour | $1.00 / 1M tokens per hour |
| Implicit storage price | None | None | None |
| Implicit lifetime | Up to 24 hours, best-effort, "most entries are evicted earlier" | Same | Same |
| Explicit TTL | Default 60 minutes; minimum 1 minute; no maximum | Same | Same |

  The Context caching limits table gives, for "Minimum cache token count for implicit and explicit caching": "Gemini 3 (with exceptions) and Gemini 4 models: 4,096 tokens", "Gemini 3.0 Flash Preview, 3.1 Pro Preview, 3.7 Flash, and 3.8 Flash (implicit caching only): 6,144 tokens", and "Gemini 2 family models: 2,048 tokens". Neither of the two India candidates is on the exception list, so 4,096 applies. The storage price is shown on the pricing page as `$0.000001` per token-hour (for 3.5 Flash and 3.5 Flash-Lite), which is $1.00 per million token-hours.

  Implicit caching:
  - "All Google Cloud projects have implicit caching enabled by default. Implicit caching provides a 90% discount on cached tokens compared to standard input tokens."
  - "In-memory caching: Cached prefixes are kept in memory. Memory capacity is limited, so prefixes are evicted as capacity is reclaimed."
  - "A cached prefix expires no later than 24 hours after it's created, and most entries are evicted earlier."
  - "To increase the likelihood of an implicit cache hit ... Place large and common contents at the beginning of your prompt. Send requests with a similar prefix in a short amount of time."
  - Hits are reported in `cachedContentTokenCount` in the response's usage metadata.

  Explicit caching:
  - Default TTL 60 minutes; `ttl` or `expire_time` can be set and updated. Minimum 1 minute; "There isn't a maximum cache duration". You are "billed for the input tokens used to create the cache at the standard input token price", plus "storage costs based on how long caches are stored".
  - Inline content limit 10 MB; larger content must come from a Cloud Storage URI.
  - The update page documents changing only the expiry time. It documents no way to change the cached content, so a Fact-Graph change means creating a new cache and deleting the old one.
  - Usage restrictions: "If the following features are specified when you create a context cache, you shouldn't specify them again in your request": `system_instructions`, `tool_config`, `tools`. Per-tenant instructions and tool definitions must therefore go in the cache, and per-call context (Doc 01:78 customer details, Doc 03's `dynamic_session_facts`) must be sent as request contents.
  - "Explicit caches interact with implicit caching, potentially leading to additional caching beyond the specified contents when creating a cache."
  - Caching with Provisioned Throughput is marked Preview ("Implicit and explicit caching are supported with Provisioned Throughput in Preview").
  - Tenant isolation: "Google Cloud uses your project number to isolate cached data, and cached content is never shared across projects. To prevent cross-user data leakage in agentic workloads, scope cached prompt data and outputs to each user session." Arohha runs many tenants in one project, so isolation must be enforced by us: every cache and every implicit prefix must be per-tenant.

- **What is actually offered versus the spec:** nothing in Google's documentation describes VRAM, pinning, or a guarantee that a prefix stays loaded. The nearest real things are (i) implicit in-memory caching, best-effort and evicted under pressure, and (ii) explicit caching, which is stored content referenced by name with a TTL you manage.

- **Source URL and date checked:**
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/context-cache/context-cache-overview (checked 2026-11-08; updated 2026-11-07 UTC)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/context-cache/context-cache-create (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/context-cache/context-cache-use (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/context-cache/context-cache-update (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/resources/supported-capabilities (Context caching row; checked 2026-11-08)
  - https://cloud.google.com/vertex-ai/generative-ai/pricing (resolves to `cloud.google.com/model-garden/pricing`, page title "Agent Platform Pricing"; storage table "Context Cache Storage price for Explicit Caching"; checked 2026-11-08; page shows no date)
- **Verdict:** `REFUTED` for "stays warm in VRAM" and `WARM_PINNED` as vendor concepts. `CONFIRMED` that implicit and explicit caching exist on both India candidates in `asia-south1`, per the Supported capabilities table.
- **Impact on the specs:**
  - Doc 02:19 and Doc 09:51 must not describe a pinned or warm-in-VRAM cache. Doc 03:30-32 is fine for explicit caches, but the compiler must check the 4,096-token minimum (a small business's Fact-Graph may fall below it, in which case no caching applies), handle TTL, and treat every Fact-Graph change (Doc 09:46, FR-16) as "create new, delete old".
  - **Cost note (computed from listed prices, not measured):** an 8,000-token Fact-Graph kept as an explicit cache costs 8,000 × $0.000001 = $0.008 per hour, or $5.76 per 30-day month per tenant. Compared with sending the same prefix uncached at non-global rates, an explicit cache pays for itself at about 0.67 cached requests per hour on 3.5 Flash (saving $0.01188 per request) and about 3.4 per hour on 3.5 Flash-Lite (saving $0.002376 per request). Implicit caching gives the same 90% discount with no storage cost whenever it hits, so explicit caches are worthwhile only for tenants busy enough to be held warm, or if the benchmark shows implicit hit rates are too unreliable.
- **Proposed ruling:** "Remove 'warm in VRAM' (Doc 02:19) and `WARM_PINNED` (Doc 09:51). Cache status values become `IMPLICIT_ONLY`, `EXPLICIT_ACTIVE`, `EXPLICIT_EXPIRED`, `CACHE_INELIGIBLE` (below 4,096 tokens). Cached content lives in `asia-south1` only. Default to implicit caching with per-tenant prefixes of at least 4,096 tokens; adopt explicit caches per tenant only where the benchmark shows it is needed. Implementation details remain open until the benchmark."

---

## Q5. Streaming and output control

- **Claim:** Doc 03:122: the model emits a one-line JSON control header on the first line, then streams the spoken text. Doc 02:62 says the model "outputs JSON control flags + conversational response stream".

- **What the official source says:**

  - **Plain-text streaming:** `streamGenerateContent` is the streaming method (Structured output page, REST section). The default response MIME type is `text/plain`: "Supported values include 'text/plain' (default) and 'application/json'. The model needs to be prompted to output the appropriate response type, otherwise the behavior is undefined." (REST `GenerationConfig` reference, updated 2026-11-03.) So plain text with a prompted first-line header is possible, but nothing in the API enforces the header.
  - **Structured output with streaming:** the Structured output page lists `streamGenerateContent` alongside `generateContent` for a request carrying `response_schema`, so streaming with a schema is a documented combination. Guarantees: "To ensure 100% valid JSON objects, requests must include both a response_schema and response_mime_type set to application/json." Without a schema, "Setting response_mime_type to application/json (JSON mode) without specifying a response_schema acts only as a strong hint". The REST reference now marks `responseMimeType` and `responseSchema` as deprecated: "Deprecated: Use responseFormat instead." The Structured output guide (updated later, 2026-11-07) still documents the old fields, so the field to use must be confirmed against the SDK at build time.
  - **Effect on header-then-speech:** a schema makes the entire response one JSON object, so "JSON line, then plain speech" cannot be produced with `responseSchema` or JSON mode. The structured alternative is a single JSON object with a `control` field first and a `speech` field last, using `propertyOrdering` so the control fields generate first: "To enforce a specific order for property generation, use the propertyOrdering field." The orchestrator would then have to incrementally parse a JSON string to feed TTS. Google does not document whether streamed chunks of schema output are individually parseable. That needs a test.
  - **Prefill is not available as a workaround:** on 3.5 Flash-Lite: "API requests where the last input turn has a role of Model aren't supported... When using the GenerateContent API: Requests where the last object in the contents array has "role": "model"." (error). So the model cannot be prefilled with `{` to force the header. The 3.5 Flash guide also warns against requiring structured pre-tool text before function calls because "the tool call may occasionally fail with a Malformed_Function_Call error".
  - **Thinking control** (exact parameter: `generationConfig.thinkingConfig.thinkingLevel`, Python `thinking_config=ThinkingConfig(thinking_level=...)`):

  | Model | Supported `thinking_level` values | Default | Thinking off? |
  | :--- | :--- | :--- | :--- |
  | `gemini-3.5-flash-lite` | MINIMAL, LOW, MEDIUM, HIGH | MINIMAL | No documented off switch; MINIMAL is the lowest setting |
  | `gemini-3.5-flash` | MINIMAL, LOW, MEDIUM, HIGH | MEDIUM | No documented off switch; MINIMAL is the lowest setting |
  | `gemini-2.5-flash` | `thinking_budget` 1 to 24,576 or 0 | Auto (up to 8,192 tokens) | "You can turn off thinking for Gemini 2.5 Flash and Gemini 2.5 Flash-Lite by setting thinking_budget to 0." |
  | `gemini-2.5-pro` | `thinking_budget` 128 to 32,768 | Auto (up to 8,192 tokens) | "You can't turn off thinking for Gemini 2.5 Pro." |
  | `gemini-3.8-flash`, `gemini-3.7-flash` | LOW, MEDIUM, HIGH | MEDIUM | MINIMAL returns an API validation error. Not in India. |
  | `gemini-4-argon` | LOW, MEDIUM, HIGH | MEDIUM | MINIMAL or `thinking_budget` returns an HTTP 400. Not in India. |
  | `gemini-3.6-flash` | MINIMAL, LOW, MEDIUM, HIGH | MEDIUM | Not in India. |
  | `gemini-3.1-flash-lite` | MINIMAL, LOW, MEDIUM, HIGH | MINIMAL | Not in India. |
  | `gemini-3-flash-preview` | MINIMAL, LOW, MEDIUM, HIGH | HIGH | Preview, global only. |
  | `gemini-3.1-pro-preview` | LOW, MEDIUM, HIGH | HIGH | Preview, global only. |

  - MINIMAL meaning: "Matches the "no thinking" setting for most queries. The model may think very minimally for complex tasks like coding. Minimizes latency for chat or high throughput applications." (3.5 Flash guide.)
  - `thinking_budget` on Gemini 3: "deprecated for Gemini 3 and later models... using it with Gemini 3 models can cause intermittent 400: INVALID_ARGUMENT errors."
  - **Multi-turn handling:** the thinking page says "MINIMAL requires thought signatures in multi-turn conversations; if omitted, the model returns a 400: INVALID_ARGUMENT error." The thought signatures page narrows this for text-only turns: "If the model response does not contain a functionCall, it might include a thought_signature in the last part of the response... Including this signature in the next request is recommended for best performance, but omitting it won't cause an error." For responses with function calls, signatures are mandatory. In streaming, "this signature might be returned in a part with empty text content, so be sure to parse all parts until finish_reason is returned by the model." Those two pages differ in emphasis, so this must be tested, especially because Doc 02:108 truncates the assistant's text after barge-in.
  - **Documented effect on time to first token:** qualitative only. "Limit the thinking budget: ... you can reduce the latency by reducing the thinking budget." "HIGH: ... The model may take longer than the MEDIUM setting to generate the first token". The migration page's comparison table rates latency as icons: 3.5 Flash-Lite "Lowest latency", 3.5 Flash "Medium latency", 3.6/3.7/3.8 Flash "Medium latency", 3.1 Pro and 4 Argon "Highest latency". No millisecond figures appear on any page checked.
  - **Sampling parameters:** 3.5 Flash guide: "The following sampling parameters are no longer recommended for Gemini 3 models: temperature, top_p, top_k." On 3.5 Flash-Lite: "Custom values for parameters like temperature, top-K, and top-P aren't supported. If you set a custom value for these parameters, that value will be ignored." and custom frequency or presence penalties return an error. Determinism for the control header cannot rely on temperature.

- **Source URL and date checked:**
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/capabilities/control-generated-output (checked 2026-11-08; updated 2026-11-07 UTC)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/reference/rest/v1/projects.locations.tuningJobs#GenerationConfig (checked 2026-11-08; updated 2026-11-03 UTC)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/thinking (checked 2026-11-08; updated 2026-11-07 UTC)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/thinking/thought-signatures (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/guides/gemini-3-5-flash (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/3-5-flash-lite (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/deploy/consumption-options (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/migrate (raw HTML latency row; checked 2026-11-08)
- **Verdict:**
  - Streaming plain text with a first-line JSON header: `CONFIRMED` as possible, but it is prompted only, not enforced by the API.
  - `responseSchema` with streaming: `CONFIRMED` as a documented combination. It cannot produce header-then-plain-speech: `REFUTED` for that format.
  - Thinking controls: `CONFIRMED` for both India candidates (`thinkingLevel: MINIMAL`), `CHANGED` from the 2.5 generation, where the control is `thinking_budget` and 0 turns thinking off on 2.5 Flash.
  - TTFT effect in milliseconds: `UNVERIFIABLE`. Google publishes only qualitative statements. Doc 02:19's 190 ms P50 and 265 ms P95 are unmeasured hypotheses.
- **Impact on the specs:** Doc 03:122's format stays, but it is a prompt-level protocol. Layer 2 of the verifier must treat a missing or malformed header as a blocked turn. The orchestrator must: (a) buffer until the first newline before any TTS; (b) set `thinkingLevel` explicitly on 3.5 Flash; (c) not set `includeThoughts`; (d) parse to `finish_reason`. Barge-in truncation (Doc 02:108) must be tested against the thought-signature rules; it is safe for text-only turns per the signature page but not for turns with function calls (Doc 01:83-84 tool calling).
- **Proposed ruling:** "Keep Doc 03:122's header-then-speech format, in plain-text mode (`text/plain`), prompt-enforced, with the verifier treating a malformed header as a block. Do not use `responseSchema` on the live call path. Set `thinkingLevel` explicitly and do not rely on temperature. Mark Doc 02:19's TTFT figures as unmeasured."

---

## Q6. Prices per million tokens (USD)

- **Claim:** Doc 05:27 budgets ₹0.25 per minute for LLM on `gemini-2.5-flash` (8k cached in, 350 out).

- **What the official source says** (Standard PayGo rates, ≤200K context where a tier exists; "Non-global" covers `asia-south1`):

| Model | Endpoint | Input | Cached input | Output (includes reasoning) | Explicit cache storage ($/1M tokens/hour) |
| :--- | :--- | ---: | ---: | ---: | ---: |
| `gemini-3.5-flash-lite` | Non-global | $0.33 | $0.033 | $2.75 | $1.00 |
| `gemini-3.5-flash-lite` | Global | $0.30 | $0.03 | $2.50 | $1.00 |
| `gemini-3.5-flash` | Non-global | $1.65 | $0.165 | $9.90 | $1.00 |
| `gemini-3.5-flash` | Global | $1.50 | $0.15 | $9.00 | $1.00 |
| `gemini-2.5-flash` | (no region split) | $0.30 (audio $1.00) | $0.03 (audio $0.10) | $2.50 | $1.00 |
| `gemini-2.5-flash-lite` | (no region split) | $0.10 (audio $0.30) | $0.01 (audio $0.03) | $0.40 | $1.00 |
| `gemini-2.5-pro`, ≤200K | (no region split) | $1.25 | $0.125 | $10.00 | $4.50 |
| `gemini-2.5-pro`, >200K | (no region split) | $2.50 | $0.25 | $15.00 | $4.50 |

  Other active models (not available in India, shown only so the comparison is complete): `gemini-3.8-flash`, `gemini-3.7-flash` and `gemini-3.6-flash` non-global $0.825 / $0.0825 / $4.125 through December 31, 2026, then $1.65 / $0.165 / $8.25 from January 1, 2027; `gemini-3.1-flash-lite` non-global $0.275 (audio $0.55) / $0.0275 (audio $0.055) / $1.65; `gemini-3.1-pro-preview` global only $2.00 / $0.20 / $12.00; `gemini-4-argon` non-global $2.20 / $0.11 / $11.00 through November 30, 2026, then $4.40 / $0.22 / $22.00.

  Batch prices (not for live calls; possible for ingestion backfill): non-global `gemini-3.5-flash` $0.825 / $0.0825 / $4.95; `gemini-3.5-flash-lite` $0.165 / $0.0165 / $1.375. Flex PayGo "doesn't support regional or multi-regional endpoints". On Priority PayGo the page says: "In general, Priority PayGo is supported on the global, us, and eu endpoints."

  Regional difference: Gemini 3 and later have separate "Non-global" rows, 10% above global. Footnote on the pricing page: "For non-global endpoints, pricing will go into effect for the Generally available Gemini 3 and later families of all Google models starting on July 1, 2026." There are no India-specific rows.

  Currency: "Prices are listed in US Dollars (USD). If you pay in a currency other than USD, the prices listed in your currency on Cloud Platform SKUs apply." The SKU page is a client-side application; the static HTML shows only "INR - Indian Rupee" as a display-currency option and no price rows, so INR prices are `UNVERIFIABLE` this way.

  Billing rule: "You're charged only for requests that return a 200 response code." Thinking tokens are billed: "You are billed for tokens generated during the thinking process."

- **Source URL and date checked:**
  - https://cloud.google.com/vertex-ai/generative-ai/pricing (resolves to `https://cloud.google.com/model-garden/pricing`, title "Agent Platform Pricing | Google Cloud"; checked 2026-11-08; page shows no last-updated date)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/flex-paygo (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/priority-paygo (checked 2026-11-08)
  - https://cloud.google.com/skus (checked 2026-11-08; INR rows not readable without client-side rendering)
- **Verdict:** `CHANGED`. Rates are confirmed as listed; the model in Doc 05:27 is past retirement. INR prices `UNVERIFIABLE` (reason above). India-specific pricing: none documented beyond the non-global uplift.
- **Impact on the specs** (arithmetic on Doc 05:27's own token figures at non-global rates; not a measurement, and no exchange rate is assumed):

  | Scenario | `gemini-3.5-flash` | `gemini-3.5-flash-lite` | `gemini-2.5-flash` (for comparison) |
  | :--- | ---: | ---: | ---: |
  | Doc 05 literal: 8,000 cached in + 350 out | $0.004785 | $0.001227 | $0.001115 |
  | Adding the 25% uncached share implied by "75% prefix-cached" (2,667 uncached in) | $0.009186 | $0.002107 | $0.001915 |

  Doc 05 budgets ₹0.25 per minute. The exchange rate at which each model just meets ₹0.25 on the literal line is ₹52.2 per USD for 3.5 Flash and ₹203.8 per USD for 3.5 Flash-Lite. On the uncached-included line it is ₹27.2 and ₹118.7. Any billing rate above these figures puts that model over the ₹0.25 budget, so compare them with the actual billing exchange rate (not assumed here) to judge fit.

  Two more points. First, Doc 05's line does not state how many LLM turns happen per call-minute, and every turn re-bills the whole prefix at the cached rate, so real cost scales with turn count; the benchmark must measure turns per minute. Second, 3.5 Flash-Lite's non-global rates are exactly 110% of 2.5 Flash's, so it is the closest cost-compatible replacement, consistent with the lifecycle page naming it as a replacement for 2.5 Flash.
- **Proposed ruling:** "Doc 05:27 is restated after the benchmark, with an explicit turns-per-minute assumption, the uncached input share, and thinking tokens. Until then the ₹0.25 figure is a hypothesis. The LLM rate input to COGS is the non-global rate for the pinned model."

---

## Q7. Quotas and capacity in `asia-south1`

- **Claim:** Doc 08:16 trips on TTFT above 650 ms or HTTP 429/5xx and fails over to Delhi. The brief asks about dynamic shared quota, 429 behaviour, and Provisioned Throughput.

- **What the official source says:**

  - The term "dynamic shared quota" does not appear on any of the current Google pages checked for this report. The concept is now **Standard PayGo with Usage Tiers**: "Standard PayGo runs on shared resources and doesn't reserve dedicated capacity or provide assured throughput during periods of high contention." Tiers are organization-level TPM thresholds; for Flash and Flash-Lite: Tier 1 ($10-$250 spend per 30 days) 2,000,000 TPM; Tier 2 ($250-$2,000) 4,000,000; Tier 3 ($2,000-$50,000) 10,000,000; Tier 4 (above $50,000) 50,000,000. Crucially: "The throughput thresholds apply to requests sent to the global endpoint."
  - On endpoint choice: "Single-region endpoints (for example, us-central1 or us-east5) are restricted to a single data center cluster and have the lowest capacity headroom."
  - On 429: "If you receive a 429 error, it doesn't indicate that you've hit a fixed quota. It indicates temporary high contention for a specific shared resource." "Single-region endpoints ... have the highest likelihood of experiencing 429 errors under load contention. Avoid pinning high-throughput Standard PayGo workloads to single-region endpoints unless required for colocation with latency-sensitive compute resources."
  - The Error 429 page: "If you don't have a Provisioned Throughput subscription and resources aren't available to your application, then an error code 429 is returned... the request isn't counted against your error rate as described in your service level agreement (SLA)."
  - On Standard PayGo availability in `asia-south1` for the active models: the 3.5 Flash and 3.5 Flash-Lite model pages have a "Standard PayGo" row listing only `global` and the `us` and `eu` multi-regions. The pages do not say whether a request to `asia-south1` without a Provisioned Throughput order is accepted.
  - **Provisioned Throughput in `asia-south1`:** 3.5 Flash page: "In asia-northeast1, asia-south1, asia-southeast1, australia-southeast1, and europe-west2, only Single Zone Provisioned Throughput is supported." 3.5 Flash-Lite page lists `asia-south1` under Provisioned Throughput. Single Zone facts: "Single Zone Provisioned Throughput lets you reserve throughput in specific regions where only one zone is available." "Pricing and units are consistent with standard Provisioned Throughput". "All requests are processed in the purchased region, including traffic that exceeds your purchased amount of throughput. This traffic is billed at the pay-as-you-go rate using buffer capacity in the region." "Single Zone Provisioned Throughput is not a Covered Service under the Monthly Latency Target Attainment Percentage SLO". To buy it: "For assistance with purchasing Single Zone Provisioned Throughput, contact your Google Cloud account representative."
  - **Minimum commitment:** minimum and increment 1 GSU. Terms: 1 week, 1 month, 3 months, 1 year. "You can't cancel your order in the middle of your term." Throughput: 3.5 Flash 675 tokens/second per GSU; 3.5 Flash-Lite 3,360 tokens/second per GSU. Burndown: input 1 token; cached input 0.1 tokens; output 6 tokens (3.5 Flash) or 9 tokens (3.5 Flash-Lite). Non-global price per GSU-hour (the page shows an hourly view, and its worked example confirms the hourly basis): 1-week $7.854; 1-month $4.068493151; 3-month $3.616438356; 1-year $3.01369863. Caching with Provisioned Throughput is Preview. For 3.5 Flash-Lite the "single zone only" reading comes from the capability table (Provisioned Throughput not supported, Single Zone PT supported on regional endpoints outside US and EU), because its model page has no explicit note.
  - **Computed, not measured:** the minimum purchase, 1 GSU for 1 week in `asia-south1`, costs $7.854 × 168 hours = **$1,319.47**. Even at ₹2 per USD this exceeds FR-11's ₹2,500. On Doc 05's literal numbers, 1 GSU supports roughly 14 concurrent 3.5 Flash calls or 51 concurrent 3.5 Flash-Lite calls, on an average-rate basis only (not burst behaviour). These are estimates for scale, not capacity claims.
  - **SLA:** Monthly Uptime 99.5% for `generateContent` and `streamGenerateContent` (95% for models designated for shorter availability). The latency SLO applies only to `streamGenerateContent` under Provisioned Throughput on the **Global Endpoint** and only for Gemini 2.5 models, measured in tokens per second. There is no TTFT SLA anywhere.
  - **Retry defaults matter for voice:** "the Python SDK automatically retries transient errors up to four times with an initial delay of approximately 1 second and a maximum delay of 60 seconds." For real-time use Google says: "Fail fast. Limit the number of retry attempts", and for regional endpoints: "If a region is overloaded, immediate retries may fail; consider failover strategies instead."

- **Source URL and date checked:**
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/standard-paygo (checked 2026-11-08; updated 2026-11-07 UTC)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/deploy/error-code-429 (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/deploy/consumption-options (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/provisioned-throughput/szpt (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/provisioned-throughput/supported-models (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/provisioned-throughput/purchase-provisioned-throughput (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/provisioned-throughput/use-provisioned-throughput (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/retry-strategy (checked 2026-11-08)
  - https://cloud.google.com/vertex-ai/generative-ai/sla (checked 2026-11-08; page undated)
  - https://cloud.google.com/vertex-ai/generative-ai/pricing (Provisioned Throughput table; checked 2026-11-08)
- **Verdict:** `CHANGED` for "dynamic shared quota" (renamed and restructured, and usage tiers apply only to the global endpoint). Regional capacity and any published `asia-south1` throughput number: `UNVERIFIABLE`, because Google publishes none. Provisioned Throughput: `CONFIRMED` available in `asia-south1` for both candidates as Single Zone only.
- **Impact on the specs:** Doc 08:16's trip condition must not fail over to `asia-south2`, which does not exist for Gemini. Google's standard remedy for 429 (global endpoint) is forbidden by FR-02. A 429 in `asia-south1` must go to the India self-hosted fallback or the human bypass (Doc 08 §2), never to global or another country. Doc 08:3's 99.95% target has no vendor backing at the LLM layer: Google's SLA is 99.5% for this API. The SDK's default retries (up to 4, starting at about 1 second) are unusable on a live call and must be disabled in the voice path, with a bounded retry budget owned by the circuit breaker.
- **Proposed ruling:** "The LLM circuit breaker never fails over to global or `asia-south2`. Failure routes to the India self-hosted fallback (Doc 08 Tier-2) or to Doc 08 §2 human bypass. SDK automatic retries are off on the voice path. Single Zone Provisioned Throughput is a founder spending decision and is not part of Phase 0."

---

## Q8. Ingestion model (Doc 01:29)

- **Claim:** Doc 01:29 and Doc 12:95 use `gemini-2.5-pro` to parse PDFs, images and voice notes.

- **What the official source says:**
  - No active Pro-class model is available in `asia-south1`. `gemini-2.5-pro` (past retirement) is available only in Global, US, Canada, Europe and `asia-northeast1`; its Data residency row has no India tick. `gemini-3.1-pro-preview` is Preview and Global endpoint only. `gemini-4-argon` (GA, in the "Gemini Pro and Argon" pricing family) is global, `us`, `eu`, `europe-west2` and `asia-southeast1` only.
  - The two models available in India both accept the needed input types. For `gemini-3.5-flash` and `gemini-3.5-flash-lite`: PDFs `application/pdf` (up to 3,000 pages per file), images `image/png, image/jpeg, image/webp, image/heic, image/heif`, audio `audio/x-aac, audio/flac, audio/mp3, audio/m4a, audio/mpeg, audio/mpga, audio/mp4, audio/ogg, audio/pcm, audio/wav, audio/webm`.
  - Quality limits relevant to SA-01: "OCR for scanned PDFs: Not used by default" (model pages), and "Accuracy: The models might hallucinate when interpreting handwritten text in PDF documents." (Document understanding page). Google gives no accuracy figures for Telugu, Hindi or other Indian-language documents.
  - Batch inference is listed as supported with localized ML processing on regional endpoints outside US and EU. Batch is designed for "Large-scale jobs where results are needed within a longer timeframe", so it does not fit the 5-minute onboarding promise in Doc 01, but it is available for later re-compiles.

- **Source URL and date checked:**
  - Model pages for `gemini-2.5-pro`, `gemini-3.1-pro`, `gemini-4-argon`, `gemini-3.5-flash`, `gemini-3.5-flash-lite` under https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/ (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/capabilities/document-understanding (checked 2026-11-08; updated 2026-11-07 UTC)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/capabilities/audio-understanding (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/capabilities/image-understanding (checked 2026-11-08)
  - https://docs.cloud.google.com/gemini-enterprise-agent-platform/resources/supported-capabilities (Batch row; checked 2026-11-08)
- **Verdict:** `REFUTED` for "a Pro-class model takes this input in `asia-south1`": none is available there. `CONFIRMED` that `gemini-3.5-flash` and `gemini-3.5-flash-lite` accept PDF, image and audio in `asia-south1`.
- **Impact on the specs:** Doc 01:29 and Doc 12:95 must change. SA-01's "handwritten registers" is at risk: Google warns about hallucination on handwritten text, so every field the compiler extracts from handwriting must go to owner review before the Fact-Graph compiles (Doc 01:48 already requires the owner to approve pre-flight responses; this extends the same approval to extracted fields). Ingestion also needs the Q3 consumption-path answer, because uploading a brochure or voice note is customer data subject to FR-02.
- **Proposed ruling:** "`GEMINI_INGESTION_MODEL` candidates are `gemini-3.5-flash` and `gemini-3.5-flash-lite` in `asia-south1`, chosen after a benchmark on synthetic rate cards and handwritten-style images in the launch languages. Handwritten-source fields always require owner approval. No Pro-class model is used, because none is available in India."

---

## What could not be verified (and what to do)

| Item | Why | How to close it |
| :--- | :--- | :--- |
| Whether `gemini-2.5-flash` still answers in `asia-south1` after the 2026-10-20 retirement date | The lifecycle page has not moved it to "Retired" and nothing states live behaviour | One synthetic probe call under FR-11 |
| Whether an on-demand (no Provisioned Throughput) request to `asia-south1` is accepted for `gemini-3.5-flash` and `gemini-3.5-flash-lite` | Model page's "Standard PayGo" row excludes `asia-south1`; nothing states the behaviour | Two synthetic probe calls under FR-11; record status code and `usageMetadata.trafficType` |
| Whether such on-demand requests, if accepted, are ML-processed in India | Supported capabilities marks PayGo not supported for localized processing | Written confirmation from Google (founder or account team); legal check of Service Specific Terms s.16, whose wording is "Multi-Region" |
| TTFT for any model in `asia-south1`, and whether caching changes it | Google publishes no millisecond figures | Phase 0 benchmark from this computer, ping recorded separately |
| Regional capacity in `asia-south1` | Google publishes no number | Observed 429 rate under a controlled load test (only with founder approval) |
| INR prices | SKU catalogue is client-rendered; no static INR rows | Founder's billing export after first test spend |
| Telugu, Hindi and Tenglish quality, and header compliance on the new models | Not documented | Phase 0 benchmark |
| Whether the founder's GCP account is under online terms or a Master Agreement | Unknown to this check; it decides abuse-monitoring prompt logging | Founder to confirm |

---

## Ranked shortlist of models to benchmark from this computer

The list is short because only two active models are available in India. All benchmark traffic is synthetic text against `asia-south1` under FR-11's ₹2,500 cap. The first test on each model is whether on-demand requests are accepted at all and what `trafficType` the response reports.

1. **`gemini-3.5-flash-lite`** (`thinkingLevel: MINIMAL`, which is its default). GA, in `asia-south1`, India ML processing listed, retirement July 21, 2027 or later. Google's comparison table (Migrate page) rates it lowest latency of the seven current models listed there, it is the cheapest India option ($0.33 / $0.033 / $2.75 non-global), and Google names it as a replacement for 2.5 Flash. Explicit and implicit caching are both supported, with a 4,096-token minimum. Main risks to measure: quality on Tenglish and Hinglish, compliance with the first-line JSON header (no prefill, sampling parameters ignored), and whether on-demand access exists.
2. **`gemini-3.5-flash`** (`thinkingLevel: MINIMAL`, must be set explicitly because the default is MEDIUM). GA, in `asia-south1`, India ML processing listed, retirement May 19, 2027 or later. Benchmark for quality comparison and as the likely ingestion model; it costs 5 times more on input and 3.6 times more on output than Flash-Lite, and Google rates its latency as medium. Must be compared at the same thinking level and with the same cached prefix.
3. **`gemini-2.5-flash`**, control only, and only if the probe call still succeeds. It is the model the specs' numbers were written against, so it gives a direct comparison for Docs 02 and 05. It must never be used beyond this baseline because its published retirement date (October 20, 2026) has passed.

No other active Gemini model qualifies for this benchmark. `gemini-3.8-flash`, `gemini-3.7-flash`, `gemini-3.6-flash`, `gemini-3.1-flash-lite`, the Pro previews and `gemini-4-argon` are all outside India and excluded by FR-02, so measuring them would not inform any decision the specs can use.
