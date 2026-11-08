# P0-V1: LLM and Vertex AI vendor check

**Owner:** Role 02 (Senior AI Engineer)
**Read:** Docs 01, 02, 03, 05, 08, 12; `engineering/spec-corrections.md`; `engineering/briefs/README.md`
**May change:** `engineering/vendor-check/01-llm-vertex.md` only
**Goal:** Establish, from Google's official pages as of today, which Gemini models we can actually use from India, and what they cost.

## Questions

1. Google's official **Vertex AI model lifecycle** page: are `gemini-2.5-flash` and `gemini-2.5-pro` still active, or scheduled for retirement or already retired? Give exact dates. (Docs 01:29, 02:19, 03:122, 08:16, 12:94-95)
2. Every currently active Gemini Flash, Flash-Lite and Pro model (`gemini-2.5-*`, `gemini-3-*`, and anything newer). For each: exact model ID, lifecycle stage (GA or preview), release date, retirement date, available in `asia-south1` on a regional endpoint (yes or no), available in `asia-south2` (yes or no). Preview models and global-endpoint-only models must be marked as such.
3. Google's official **data residency and ML processing** page: is ML processing guaranteed to stay in India for the active Flash model when called through the `asia-south1` regional endpoint? Is `asia-south2` (Delhi) on the processing-region list for the active Flash model? Does anything (grounding, global endpoint, caching, abuse monitoring, logging) move prompts out of region? How do we turn off any prompt logging or caching that would leave India?
4. **Context caching** on each candidate: explicit and implicit, whether supported in `asia-south1`, minimum token size, TTL rules, storage price, read discount, and limits. Doc 02:19 says the Fact-Graph "stays warm in VRAM" and Doc 09:51 shows `WARM_PINNED`. What is actually offered?
5. **Streaming and output control.** Can a candidate stream plain text with a first-line JSON header (Doc 03:122)? Does `responseSchema` or JSON mode work with streaming, and would it break the header-then-speech format? Which candidates can turn thinking off or set it to minimum, and how (exact parameter)? What is the documented effect on time to first token?
6. **Prices** per million tokens for each candidate (input, output, cached input, cache storage), and any India-specific or regional price difference.
7. **Quotas and capacity** in `asia-south1`: dynamic shared quota, 429 behaviour, provisioned throughput availability and minimum commitment.
8. **Ingestion model** (Doc 01:29): which active Pro-class model takes PDF, image and audio input in `asia-south1`?

## Acceptance tests

- Every question has a verdict and a source URL, or is marked `UNVERIFIABLE` with the reason.
- A table of candidates lists exact model IDs with all fields from question 2.
- The file ends with a ranked shortlist (at most 4) of models to benchmark from this computer, with the reason for each.
