# P0-V2 Vendor Check: Speech Vendors and Open-Weight Models

**Owner:** Role 03, Senior AI Research Scientist
**Brief:** `engineering/briefs/P0-V2-speech.md`
**Checked:** 2026-11-08 for every source below, unless an entry states otherwise.
**Method:** Official vendor pages, official model repositories and the Hugging Face API, read-only. No account, no sign-in, no credentials, no paid actions. Where a table was too large to read reliably, the raw page was downloaded and parsed, and that is stated.
**Nothing here is measured.** This is a documentation check. Every latency, throughput and quality figure is a vendor statement or a spec hypothesis (standing rule 8). "Vendor documents X" and "vendor does not document X" are kept separate throughout, and `UNVERIFIABLE` is used where a page does not say or could not be read.

## Summary in plain language

1. **Sarvam says India, but the contract is not public.** Its Trust Center says production runs on Azure Central India and data stays in India. Its Terms of Service (Version 2.0, effective 2026-07-29) say Sarvam "may transfer it to other countries where we and our service providers operate". The Data Processing Addendum that would settle this is available only on request. So India-only processing is a vendor statement, not something we can certify today. FR-02 needs a signed term before real callers.
2. **The spec's speech-to-text endpoint is wrong.** Doc 12:87 points at the legacy translate socket. The current voice-agent endpoint is `wss://api.sarvam.ai/speech-to-text-realtime/ws`, models `saaras:v3-realtime` (default) or `saaras:v4`. It accepts 8 kHz `mulaw`/`alaw`/PCM and returns real partial transcripts. It is labelled beta in one place. The GA fallback socket is `wss://api.sarvam.ai/speech-to-text/ws`, which has no partials and no G.711.
3. **`auto-code-switch` does not exist.** The nearest controls are `language_code` per tenant or `auto`, and `mode=codemix` on final transcripts. Digit normalization is documented for final transcripts on the default `transcribe` mode; whether partials are normalized is not documented.
4. **Bulbul v4 Flash exists** (`bulbul:v4-flash`), with Telugu, Hindi and English personas. Only 4 of its 222 voices are Telugu. Sarvam says romanized Indic text degrades quality, so the spec's romanized Telugu examples need changing.
5. **Sarvam prices differ from Doc 05.** Speech-to-text is ₹0.49 per minute on pay-as-you-go (about ₹0.0082/s, half Doc 05's rate). Bulbul v4 Flash is ₹2.00 per 1,000 characters at standard price, ₹1.00 under a 50% promotion that ends **2026-11-12**, four days from today. Doc 05 assumes ₹0.50. Using Doc 05's own usage numbers, COGS rises from ₹1.60 to ₹2.36–₹2.65 per minute at pay-as-you-go standard prices. That is a founder decision.
6. **Cartesia's default API does not guarantee India.** `api.cartesia.ai` "automatically routes each request to the closest endpoint". Dedicated India deployments are Enterprise-only, with no published URL. Sonic-2, named in the specs, "will stop working after October 20, 2026", so it is already gone. The current model is `sonic-3.6`, which covers Telugu and Hindi.
7. **Google's speech fallbacks are not available as the specs say.** Chirp 2 is not offered in `asia-south1`, and it is not available for Telugu or Hindi streaming. Chirp 3 has one 2025 release note about a public preview in `asia-south1`, but Google's current tables show nothing for Telugu or Hindi there. Cloud Text-to-Speech has no `asia-south1` endpoint for its Chirp or Gemini models.
8. **Three named open-weight models do not exist under those names:** `Orpheus-Indic-3B`, `F5-TTS-Indic` and `Whisper-Large-v3-Turbo-Indic`. Real alternatives exist, but none has documented low-latency streaming for Telugu, and none has been tested by us. Doc 11:45's LoRA target list matches Parler-TTS only; on Orpheus-style models `out_proj` does not exist and would be silently skipped, and none of its names exist in F5-TTS's attention module.
9. **As of today there is no working India-based fallback for speech-to-text or for text-to-speech.** Candidates exist on paper (the table at the end of this file names them). Under FR-02, if Sarvam fails, the call goes to a human.

---

## Q1. Where does Sarvam process audio and text?

**Claim or question.** Doc 08:15 and 08:17 place Sarvam in an "India Sovereign Cluster"/"India Cluster". FR-02 requires audio, transcripts, prompts and inference to stay physically in India on primary and failover paths.

**What the official sources say.**

*Trust Center (vendor page):*
- Headline: "Complete data residency in India."
- Commitment: "We don't move it across borders unless you ask us to."
- FAQ, "Where does Sarvam store customer data?": "In India, for Indian customers. Our managed production environment runs on Microsoft Azure's Central India region, and our LLM inference runs on sovereign GPU infrastructure operated by Yotta and NxtGen."
- Controls list: "India-only residency for Indian deployments" (the page does not define "Indian deployments").
- Retention: "Retention is configurable per customer and per data category, covering audio, transcripts, and structured metadata." "We support an ephemeral mode where data passes through our systems only for processing and is purged immediately afterwards." "Customers can opt out of audio storage entirely."
- Training: "we do not use one customer's data to train or fine-tune models for any other customer." Controls: "Customer data is never used to train models for other customers".
- Certifications: "We're ISO 27001:2022 certified and hold a SOC 2 Type I report." DPDP status is "In progress".
- Resources list, entry "Data Processing Addendum": "Our standard DPA covering Sarvam's role as a processor under DPDP and equivalent regimes." Offered as "Request", not as a public document. "Most reports are released under a mutual NDA."

*Product page for the speech-to-text API:* "All processing happens within India. No cross-border transfers." "Data deleted after processing by default." "Zero data retention after processing unless you explicitly request it." "Your API inputs are never used for model training."

*Terms of Service, Version 2.0, effective July 29, 2026:*
- §8.2: "We process and store information in India and may transfer it to other countries where we and our service providers operate, in each case in accordance with the Privacy Policy and applicable law."
- §8.1: where the Offerings are used by a Customer and involve processing personal data on the Customer's behalf, the DPA applies, with the Customer as controller and Sarvam as processor. The DPA text is not on the page.
- §17.5: "Where and to the extent we use Inputs, Outputs or usage data for training our machine-learning models, we will do so in accordance with the Privacy Policy and applicable law, and (where required) subject to your consent, which you may decline or withdraw in accordance with the Privacy Policy; in such cases, access to certain Offerings may be restricted."

*Privacy Policy, updated July 29, 2026:*
- Scope: "This Privacy Policy does not apply to content that we process on behalf of customers of our business offerings, such as our enterprise accounts. Our use of that data is governed by our customer agreements covering access to, and use of, those offerings."
- Heading "Cross-Border Data Transfers": "Personal data may be transferred to and processed in countries outside India, including:" "United States: Cloud infrastructure (AWS, GCP, Azure), analytics providers", "European Union: Certain model providers, security vendors", "Other jurisdictions: As necessary for Service provision". "Data Localization: Sensitive personal data of Indian users is stored in India where feasible".
- Heading "AI Model Training & Your Data": "Default Policy: Opt-In" followed by "We use Your content (including inputs, uploads, prompts, or generated outputs) to train, fine-tune, and/ or improve our AI models unless you explicitly opt-out".
- Retention table: "Your Content (Inputs/Outputs)": "User-configurable (default: 30 days after last access)".

*EULA, last modified 22 May 2026:* "Sarvam will not use Your Content to train our AI models unless you provide explicit opt-in consent."

**What the vendor does not document.** Whether speech inference specifically runs in India (the Trust Center sentence covers the "managed production environment" and "LLM inference", not ASR/TTS by name). Whether a self-serve API account counts as an "Indian customer", an "Indian deployment" or a "business offering". The sub-processor list. The DPA terms themselves. The Privacy Policy, EULA and product page also contradict each other on the training default.

**Sources (checked 2026-11-08).**
- https://www.sarvam.ai/trust-center
- https://www.sarvam.ai/try/speech-to-text-api
- https://www.sarvam.ai/terms-of-service
- https://www.sarvam.ai/privacy-policy
- https://www.sarvam.ai/eula

**Verdict.**
- Vendor publicly states India-hosted production and India data storage: `CONFIRMED` as a vendor statement.
- India-only processing as a binding commitment for API customers, including sub-processors, with no training on our content and zero retention: `UNVERIFIABLE`. The DPA is request-only (NDA for most documents), I did not contact Sarvam (brief forbids contact forms), and the public Terms reserve cross-border transfer.

**Impact on the specs.** FR-02 and Doc 08:4 cannot be certified against Sarvam on public documents. Phase 0 is unaffected, because FR-11 allows Sarvam tests and test data is always synthetic. Doc 08:15 and 08:17's "India Sovereign Cluster" wording is a claim we cannot yet evidence.

**Proposed ruling (PR-V2-01, founder decision: compliance).** Sarvam stays the primary ASR/TTS vendor. Before any real caller audio, transcript or text reaches Sarvam, the founder obtains a signed DPA or order form that states, for ASR and TTS: India-only processing and storage including all sub-processors, no training on inputs or outputs, zero retention or ephemeral mode for audio and text, and that the account is on the terms that apply to business customers. Until then, Sarvam calls carry synthetic data only.

---

## Q2. Streaming ASR: endpoint, models, audio formats, partials

**Claim or question.** Doc 12:87 sets `SARVAM_ASR_WS_URL=wss://api.sarvam.ai/speech-to-text-translate/ws`. Doc 02:18 and 02:56 assume "Sarvam Saaras" streams partial transcripts over WebSocket. Doc 02:16 assumes G.711 passthrough into the pipeline.

**What the official sources say.**

*Endpoints:*
- "Which Speech-to-Text API to Use" lists four transports. Realtime is `GET /speech-to-text-realtime/ws`, best for "Voice agents, live captions with barge-in, call streaming". WebSocket (Legacy) is `GET /speech-to-text/ws`, "superseded by Realtime for new work".
- On the translate endpoint: "The dedicated **Speech-to-Text-Translate** endpoints are legacy (`saaras:v2.5`) and don't support `mode`." The legacy streaming guide says the translate streaming endpoint "defaults to **Saaras v3**", so the two Sarvam pages disagree on its default model. Both treat it as translation and legacy.
- Full URLs: `wss://api.sarvam.ai/speech-to-text-realtime/ws` and `wss://api.sarvam.ai/speech-to-text/ws`.

*Models:*
- Realtime: "`saaras:v3-realtime` is the default; `saaras:v4` is also available on this endpoint".
- Legacy WebSocket: "now defaults to `saaras:v4`; `saaras:v3` still accepted".
- Models page: "Saaras v4 ... Latest, default ASR model" (23 languages), Saaras v3 "Previous ASR model, still available".
- Saaras v2.5 is the older translate-only model.

*Beta status of Realtime:* the legacy guide calls it "`saaras:v3-realtime`, beta". The Realtime API reference lists close code 4000 as "Application rejection (beta denied, invalid model, unsupported `language_code` / query param, gRPC backend unavailable)". The Realtime guide lists 4000 as "Invalid `model`/`language_code`/parameter, or account not enabled". The Realtime guide itself never says beta.

*Audio input:*
- Realtime: `encoding` is "`linear16`, `linear32`, `mulaw`, or `alaw`. Mono only." `sample_rate` is "`8000` or `16000` only; any other value closes the connection (code `4000`)."
- Legacy: "**WAV and raw PCM only** (`wav`, `pcm_s16le`, `pcm_l16`, `pcm_raw`)". "Other formats like MP3, AAC, OGG, etc. are not supported for WebSocket streaming." `sample_rate` 8000 is a connection-level option; "For 8kHz audio, **always set `sample_rate=8000` in both connection and transcribe/translate calls**".
- REST: raw PCM "must be 16 kHz" (Saaras model page).

*Partial and final results:*
- Realtime: "Real `transcript.partial` events throughout the utterance", one `transcript.final` per utterance.
- Legacy: "None; only a final transcript per utterance".
- Realtime `stream_type`: `fast` ("Conversational voice agents where snappy barge-in matters most"), `balanced` (default), `simulated` (no partials).
- `mode` is "Task applied to the **final** transcript only". "Partials are always plain transcription."

*Turn detection:* `endpointing` is `vad` (default; `silence_duration_ms` default `500`) or `manual` (client sends `speech_start`/`speech_end`/`flush`). Sarvam's own best practice: "Drive barge-in off `vad.speech_start` or early partials, not `transcript.final`."

*Keepalive:* close code `1008` is "Inactivity timeout, send periodic `ping`s to avoid this".

*Latency:* the Realtime guide gives no number. The STT product page lists "<250ms" as "Median latency". The vendor blog of 2026-02-11 says "In Fast mode, the endpoint guarantees less than 150 milliseconds time to first token", marked "Coming Soon" at that date. None of these are our measurements. Doc 02:18's 110 ms P50 / 160 ms P95 is untested.

**Sources (checked 2026-11-08).**
- https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/which-api-to-use
- https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming
- https://docs.sarvam.ai/api-reference-docs/api-guides-tutorials/speech-to-text/streaming-api
- https://docs.sarvam.ai/api-reference/speech-to-text/transcribe/realtime/ws
- https://docs.sarvam.ai/api-reference-docs/speech-to-text/transcribe/ws
- https://docs.sarvam.ai/api/getting-started/models
- https://docs.sarvam.ai/api/api-guides-tutorials/models/saaras
- https://www.sarvam.ai/apis/speech-to-text
- https://www.sarvam.ai/blogs/asr

**Verdict.**
- Doc 12:87 as a transcription endpoint: `REFUTED`. It is the legacy translate socket.
- Doc 02 model name "Saaras": `CONFIRMED` as the family name. The specs name no version; current IDs are `saaras:v4`, `saaras:v3-realtime`, `saaras:v3`.
- 8 kHz G.711 input: `CONFIRMED` on Realtime (`encoding=mulaw|alaw`, `sample_rate=8000`). On Legacy, 8 kHz PCM is accepted but G.711 is not.
- Partial transcripts: `CONFIRMED` on Realtime only. `REFUTED` for the legacy socket.
- Realtime availability to our account: `UNVERIFIABLE` until a key is tested, because beta status and "account not enabled" are documented.

**Impact on the specs.** Doc 12:87 must change. Doc 02:18's 110 ms finalization tail cannot hold with the Realtime default of 500 ms server silence detection. The design needs `endpointing=manual` driven by our Silero and SmartTurn turn detection (Doc 02:53), with `speech_end` or `flush` on the socket, or a low `silence_duration_ms`. `pipeline/sarvam_asr_stream.py` (Doc 12:23) must also handle reconnects on 1003 and 1008.

**Proposed ruling (PR-V2-02, Chief Architect).** Set `SARVAM_ASR_WS_URL=wss://api.sarvam.ai/speech-to-text-realtime/ws`. Default to `model=saaras:v3-realtime` and benchmark `saaras:v4` against it in the Phase 0 latency spike. Use `encoding=linear16` at `sample_rate=8000` after our denoiser (`mulaw` stays available), `stream_type=fast`, and manual endpointing from our VAD. If the Realtime beta is not enabled on the founder's key, fall back to `wss://api.sarvam.ai/speech-to-text/ws` for the benchmark only, and record the absence of partials as a known gap against Doc 02 §4. Doc 02's "Saaras" means `saaras:v3-realtime` or `saaras:v4` as selected by that spike.

---

## Q3. `auto-code-switch` with regional priors, and numeric normalization

**Claim or question.** Doc 02:80: "Set Sarvam Saaras to `auto-code-switch` with regional prior derived from the business's primary city code or configured state (e.g., `te-IN` + `en-IN`...)". Doc 02:81: "normalize spoken numbers into digits (`"ten thirty"` → `10:30`, `"fifteen hundred"` → `1500`) so downstream Fact-Graph matching is 100% deterministic."

**What the official sources say.**
- No parameter named `auto-code-switch`, and no parameter for a language pair or regional prior, appears in the Realtime parameter table, the legacy API reference or the Saaras model page.
- `language_code`: "BCP-47 code of the input audio, or `auto` for adaptive language detection". One value per connection.
- With `language_code="auto"`, partials and finals "include a detected `language` field".
- Modes: `transcribe`, `translate`, `verbatim`, `translit`, `codemix`. `codemix` is "Code-mixed text with English words in English and Indic words in native script", and on Realtime applies to the final only.
- `prompt` is an "Optional terminology hint applied to the final transcript." `keyterms` is a "JSON-encoded list of up to 50 keyterms (64 characters each) to bias recognition. **`saaras:v4` only.**"
- Mid-call change: `language_code`, `prompt`, `mode`, `stream_type`, `endpointing` can be changed by `config.update` at the next utterance boundary.
- Numeric: the Saaras model page describes `transcribe` as "Standard transcription in the original language with proper formatting and number normalization", with the example output `मेरा फोन नंबर है 9840950950`. `verbatim` is "Exact word-for-word transcription without normalization, preserving filler words and spoken numbers as-is".
- FAQ (billing): "Language detection (+10%)" as a surcharge. The FAQ uses older plan names (it refers to a "Starter" plan), so it may be out of date.

**Sources (checked 2026-11-08).**
- https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming
- https://docs.sarvam.ai/api/api-guides-tutorials/models/saaras
- https://docs.sarvam.ai/api/speech-to-text/faq

**Verdict.**
- `auto-code-switch` with regional priors: `REFUTED` as a named mode. The nearest documented controls are per-connection `language_code` or `auto`, plus `mode=codemix` on finals.
- Digit normalization on the default `transcribe` mode: `CONFIRMED` for finals, using a phone-number example.
- Doc 02:81's specific forms (`10:30`, `1500`): `UNVERIFIABLE`; only a digit-run example is published.
- Normalization on partial transcripts: `UNVERIFIABLE`. The docs say `mode` applies to the final transcript only and "Partials are always plain transcription", which does not say whether digits are normalized in partials. This needs a test.
- "100% deterministic": `UNVERIFIABLE` and not a vendor claim.

**Impact on the specs.** Doc 02 §3.1 cannot be configured as written. Speculative prefetch on partials (Doc 02:59) must assume numbers may arrive un-normalized and in native script until a test shows otherwise. Doc 03's Fact-Graph matching cannot rely on vendor normalization alone.

**Proposed ruling (PR-V2-03, Chief Architect).** Replace the `auto-code-switch` wording: set `language_code` per tenant locale (`te-IN` or `hi-IN`; `en-IN` for English tenants), use `mode=codemix` where the Phase 0 evaluation favours it, and test `language_code=auto` only as an alternative with its possible +10% surcharge checked on free credits. Keep our own deterministic number normalizer after ASR, and treat vendor digit output as advisory. Remove the "100% deterministic" claim.

---

## Q4. Bulbul v4 Flash, TTS WebSocket, formats, languages, lexicon

**Claim or question.** Docs 02:20, 05:28, 08:17: "Sarvam Bulbul v4 Flash". Doc 12:88: `SARVAM_TTS_WS_URL=wss://api.sarvam.ai/text-to-speech/ws`. Doc 02:68: "8kHz μ-law/PCM". Doc 09:63 and Doc 10:106-111: phoneme lexicon with IPA overrides.

**What the official sources say.**

*Model:* "`bulbul:v4-flash` (latest, recommended for new integrations), `bulbul:v3` (stable; API default when `model` is omitted), `bulbul:v2` (legacy)". Vendor launch post dated Oct 13, 2026: "under 250 ms time-to-first-audio in production". Changelog, 2026-10-14: "Bulbul V3 reaches end of life on Voice Agents on November 10, 2026", which affects the Samvaad product only, not the TTS API.

*Default-model conflict:* the WebSocket API reference shows `bulbul:v2` as the socket default, while the model page says `bulbul:v3` is the API default when `model` is omitted. Always pass `model` explicitly.

*Endpoint:* `wss://api.sarvam.ai/text-to-speech/ws?model=bulbul:v4-flash`. Frame order per utterance is config, then text, then flush (from the best-practices guide). `{"type":"ping"}` keeps idle links open, and "The connection automatically closes after one minute of inactivity." Text message size: 1 to 2,500 characters; "recommended under 500 for lowest latency". `flush` "Forces the text buffer to process immediately, regardless of the min_buffer_size threshold."

*Output sample rates (streaming and WebSocket):* 8000, 16000, 22050, 24000 Hz. Default 22050. Best practices: "**Defaults to start:** agents — `wav` @ **16 kHz**; telephony — `wav` @ **8 kHz**."

*Output codecs over WebSocket: the docs disagree.*
- Best-practices table: "`wav`, `mp3`, `flac`, `aac` (`wav`, `mp3` on WebSocket)".
- WebSocket API reference: `linear16`, `mulaw`, `alaw`, `opus`, `flac`, `aac`, `wav`, `mp3` (default `mp3`).
- WebSocket guide: `mp3`, `wav`, `aac`, `opus`, `flac`, `linear16`.

*Languages on v4 Flash:* Hindi, English, English–Hindi (`enhi`), Bengali, Gujarati, Kannada, Marathi, Punjabi, Tamil, Telugu, mapped with BCP-47 `language_code` (`hi-IN`, `en-IN`, `te-IN`). 222 voices. Telugu has 4: `kavitha_te_conversation`, `kavitha_te_narration`, `pooja_te_conversation`, `tarun_te_narration`. Hindi and English have many more, and `enhi` personas exist for mixed English-Hindi. There is no Telugu-English bilingual persona.

*Writing text:* "For conversational Hinglish, write **English in Latin script** and **Indic words in native script**". "Romanised Hindi/Tamil/etc. degrades quality — the model was trained on native scripts." v4 Flash is "stricter about script".

*Numbers:* "With `enable_preprocessing: true`, do **not** hand-expand numbers, dates, or currency into words — you will usually get a worse reading than the model's language-specific rules."

*Lexicon:* a pronunciation dictionary (`dict_id`) exists: JSON mapping per language code, "no special phoneme notation, no markup" (native-script or Latin respelling only, no IPA). Limits: "Words per dictionary | 100", "Dictionaries per user | 10", "Dictionaries per request | 1". "The same `dict_id` works across REST, HTTP Stream, and WebSocket." Model support is inconsistent: the limits table says "`bulbul:v3` only", while the same page's examples, the API reference and the best-practices guide use it with `bulbul:v4-flash`. SSML: Bulbul "does not support SSML tags".

*Controls:* `pace` 0.5 to 2.0. `temperature` is "Silently ignored" on v4 Flash.

**Sources (checked 2026-11-08).**
- https://docs.sarvam.ai/api/api-guides-tutorials/models/bulbul
- https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/best-practices
- https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/overview
- https://docs.sarvam.ai/api-reference-docs/text-to-speech/stream
- https://docs.sarvam.ai/api-reference-docs/api-guides-tutorials/text-to-speech/streaming-api/web-socket
- https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/voices
- https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/pronunciation-dictionary
- https://www.sarvam.ai/blogs/bulbul-v4-flash
- https://www.sarvam.ai/apis/text-to-speech
- https://docs.sarvam.ai/changelog.md

**Verdict.**
- "Bulbul v4 Flash" exists: `CONFIRMED`, as model ID `bulbul:v4-flash`.
- Doc 12:88 WebSocket endpoint: `CONFIRMED`; `?model=bulbul:v4-flash` must be sent.
- 8 kHz output: `CONFIRMED`. 8 kHz μ-law on the WebSocket for v4 Flash: `UNVERIFIABLE`, because the docs conflict.
- te-IN, hi-IN, en-IN: `CONFIRMED`.
- Lexicon: `CHANGED`. A pronunciation dictionary exists (capped, no IPA); whether v4 Flash supports it is contradictory across vendor pages.

**Impact on the specs.**
- Request `wav` or `linear16` at 8 kHz and transcode to G.711 ourselves. Doc 11 Stage 4 applies a presence filter "prior to G.711 μ-law quantization", so we need PCM anyway.
- Doc 09:63 and Doc 10:111's IPA overrides cannot be delivered through Sarvam. Track A must apply native-script respelling in our own code (Doc 11 Stage 2 already does); `dict_id` is at most an optimization, capped at 100 words × 10 dictionaries per account.
- Doc 02:88's example and Doc 11:24's "Pure Telugu Mode" output are romanized; Track A should emit Telugu script for Telugu words and Latin script for English.
- Sarvam's "do not hand-expand currency" guidance conflicts with Doc 11 Stage 1 and Role 03's rejection trigger (numeric currency must not reach TTS). Both paths need the Golden Suite: Track A expansion with `enable_preprocessing=false`, versus raw numbers with `enable_preprocessing=true`. MOS numbers will be measured, not assumed.
- Doc 02:88 dispatches per clause; the client must send `flush` after each clause or text waits for `min_buffer_size`.

**Proposed ruling (PR-V2-04, Chief Architect).** Record `bulbul:v4-flash` as the TTS model name, sent explicitly on every connection, with `speech_sample_rate=8000` and `output_audio_codec=wav`, transcoded locally to G.711. Track A produces native-script Indic text and is the system of record for tenant lexicons. Doc 09 and Doc 10's IPA requirement applies only to providers that accept IPA.

---

## Q5. Sarvam prices, billing units, rate limits

**Claim or question.** Doc 05:26: ASR billed on "VAD-gated speech seconds" at ₹0.0166/s, about 24 seconds per minute, ₹0.40/min. Doc 05:28: TTS ₹0.0005 per character, about 640 characters per minute, ₹0.32/min.

**What the official sources say.**

Prices are read from the structured price data embedded in the public pricing page, and cross-checked against the docs pricing page. All prices exclude GST.

*Speech-to-text, ₹ per minute ("Priced per minute, billed per second", real-time, streaming and batch alike):*

| Plan | Pay as you go | Pro | Growth | Business |
| :--- | ---: | ---: | ---: | ---: |
| Real-time, streaming, batch | 0.49 | 0.45 | 0.41 | 0.38 |
| Derived per second | 0.00817 | 0.00750 | 0.00683 | 0.00633 |

*Text-to-speech, ₹ per 1,000 characters ("Priced per 1,000 characters, rounded to the nearest character", same rate on REST, HTTP streaming and WebSocket):*

| Model | Pay as you go | Pro | Growth | Business |
| :--- | ---: | ---: | ---: | ---: |
| Bulbul v4 Flash, promotional, `priceValidUntil` 2026-11-12 | 1.00 | 0.925 | 0.85 | 0.80 |
| Bulbul v4 Flash, standard (crossed-out price on the page) | 2.00 | 1.85 | 1.70 | 1.70 |
| Bulbul v3 | 3.00 | 2.85 | 2.70 | 2.60 |

The offer text on the pricing page reads "Limited time, 50% off until 12 Nov". The docs pricing page lists only the promotional v4 Flash rates (1.00, 0.925, 0.85) with no mention of the promotion. Plan fees: Pro ₹9,999, Growth ₹49,999, Business ₹1,99,999 per month, each returned in full as credits. Enterprise is custom.

*Billing unit:* pricing page: "Text to Speech is billed by characters, Speech to Text by audio duration". STT FAQ: "Rounded up to the nearest second" and "Minimum charge: 1 second". Surcharges in the FAQ: "Speaker diarization (+20%)", "Language detection (+10%)". Realtime guide: "`session.end` (includes `audio_duration_s`, the billed audio)" and "Reconcile billing against `session.end.audio_duration_s`, the server-authoritative value." None of the pages say whether silence inside a stream is billed, and none describes billing on VAD-gated speech only. The docs do not say how a "character" is counted for Telugu or Devanagari text.

*Rate limits:*

| Limit | Pay as you go | Pro | Growth |
| :--- | ---: | ---: | ---: |
| STT WebSocket streaming (concurrent) | 20 | 100 | 100 |
| TTS WebSocket streaming (concurrent) | 60 | 200 | 1,000 |
| STT real-time REST | 60/min | 100/min | 4,000/min |
| TTS REST and HTTP streaming | 60/min | 200/min | 1,000/min |

Business limits are not on the docs page; Enterprise is custom. "Per-account enforcement: limits apply to your account as a whole, not individual API keys." "The limiter reacts to how fast new connections are opened, not how many are held open at once". "A rejected connection is closed, not queued." Close code `1003`. The docs do not say whether the Realtime STT socket shares the "WebSocket Streaming" limit with the legacy socket.

**Sources (checked 2026-11-08).**
- https://www.sarvam.ai/api-pricing
- https://docs.sarvam.ai/api/getting-started/pricing
- https://docs.sarvam.ai/api/speech-to-text/faq
- https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming
- https://www.sarvam.ai/apis/text-to-speech

**Verdict.**
- ASR rate ₹0.0166/s: `CHANGED`. Current pay-as-you-go is ₹0.49/min, about ₹0.0082/s.
- ASR billed on "VAD-gated speech seconds": `UNVERIFIABLE`. The billing unit documented is audio duration; nothing is documented for silence. To bill speech only, we would have to send only speech, and that needs a test.
- TTS ₹0.0005/char: `REFUTED`. The real figure is ₹0.002/char standard, ₹0.001/char promotional until 2026-11-12, on pay-as-you-go.
- Concurrency and rate limits: `CONFIRMED`, as listed.

**Impact on the specs (derived from Doc 05's own usage assumptions, not measured).** Other layers held at Doc 05's ₹0.88 per minute (telco, LLM, infra, WhatsApp). Those are unverified here and belong to other briefs. Retail stays at ₹6.00 per minute (FR-01).

| Scenario | ASR ₹/min | TTS ₹/min | Total COGS ₹/min | Gross margin |
| :--- | ---: | ---: | ---: | ---: |
| Doc 05 as written | 0.40 | 0.32 | 1.60 | 73.3% |
| Pay as you go, promotional, ASR on 24 s of speech | 0.196 | 0.64 | 1.716 | 71.4% |
| Pay as you go, standard after 2026-11-12, ASR on 24 s of speech | 0.196 | 1.28 | 2.356 | 60.7% |
| Pay as you go, standard, ASR on full 60 s | 0.49 | 1.28 | 2.65 | 55.8% |
| Growth, standard, ASR on 24 s of speech | 0.164 | 1.088 | 2.132 | 64.5% |
| Growth, standard, ASR on full 60 s | 0.41 | 1.088 | 2.378 | 60.4% |

From 2026-11-13, Doc 05's ₹1.60 target and its ₹2.13 upper bound are exceeded on pay-as-you-go. Doc 09:107's 65% margin flag would fire on every call in most scenarios. Bulbul v3 would cost ₹1.92 per minute at 640 characters. The STT WebSocket limit of 20 concurrent on pay-as-you-go is a hard ceiling on concurrent calls across the whole platform (Doc 08:37 sizes 45 calls per node).

**Proposed ruling (PR-V2-05, founder decision: money).** Replace Doc 05's ASR and TTS rows with the figures above, name the plan the founder chooses, and record that promotional TTS pricing ends 2026-11-12. Keep ₹6.00 per minute. Add a Phase 0 test on Sarvam's free ₹100 credits to find out whether silence is billed (send silence, read `session.end.audio_duration_s`), how Telugu characters are counted, and whether `language_code=auto` adds 10%. Use `audio_duration_s` as the ASR quantity in `call_cogs_audit`. Doc 05's COGS range and Doc 09:107's 65% threshold are the founder's to re-set once real costs are measured.

---

## Q6. Cartesia: data location, models, Telugu and Hindi, API, price

**Claim or question.** FR-08 allows Cartesia for benchmarking and opt-in comparison only, never failover. Docs 09:114, 11:8 and 11:12 name "Cartesia Sonic-2". Where does Cartesia process data, is an India region offered, and what is current?

**What the official sources say.**

*Data location:*
- Regional endpoints page: "By default, all API requests go to `api.cartesia.ai`, which automatically routes each request to the closest endpoint." "Enterprise customers can also access dedicated deployments directly in regions including: United States, European Union, United Kingdom, India, Australia." "A regional deployment serves your requests from infrastructure in that region." "To get access, contact support@cartesia.ai or your Cartesia account team." No India URL is published.
- India page (marketing): "Hosted in India, built for compliance". "Every request is processed on dedicated Indian infrastructure, built to support DPDP Act requirements." "sub-90ms latency" is claimed without methodology. It does not say which customers this applies to.
- Terms of Service, last revised June 14, 2024: "The Services are controlled and offered by Cartesia from its facilities in the United States of America." Inputs and outputs "may be used by Cartesia to train, enhance, evolve and improve" its models unless otherwise agreed; opt-out is by form, going forward only.
- Privacy Policy, last revised June 14, 2024: "the Services are designed for users in the United States only and are not intended for users located outside the United States."
- DPA: states no processing location and does not offer region selection. Transfers are addressed for the EU-US framework, SCCs and the UK addendum.
- Zero Data Retention: "You must be on an enterprise plan to enable ZDR."

*Models:* `sonic-3.6` is the current GA model (dated snapshot `sonic-3.6-2026-08-27`), with `sonic-3.5` and `sonic-3` still served. "sonic-2 and all sonic-2-* snapshots will stop working after October 20, 2026." The same sentence applies to `sonic-turbo`. Sonic-2 snapshots covered 8 languages and no Telugu (the sunsetted 2025-03-07 snapshot had Hindi).

*Telugu and Hindi:* `sonic-3.6` lists 44 languages including `hi` and `te`. The page also says "Hinglish support — Sonic 3.6 has expanded support for Hindi transcripts written in Latin script".

*WebSocket API:* `wss://api.cartesia.ai/tts/websocket`, with the `cartesia_version` parameter (example value `2026-08-14`). Request fields include `model_id`, `transcript`, `voice`, `output_format`, `context_id`, `language` or `locale`, `continue`, `max_buffer_delay_ms` (0 to 5000), `add_timestamps`, `add_phoneme_timestamps`, `pronunciation_dict_id`. Word timestamps arrive as `timestamps` messages with `word_timestamps`. The endpoint comparison page says timestamps have "model and language limits apply" without listing them; Telugu and Hindi timestamp support is not stated.

*Output:* WebSocket supports the `raw` container only, with `pcm_f32le`, `pcm_s16le`, `pcm_mulaw`, `pcm_alaw`, at 8000, 16000, 22050, 24000, 44100, 48000 Hz.

*Price:*

| Plan | Monthly | Credits | TTS concurrent | Overage per 1M credits |
| :--- | ---: | ---: | ---: | ---: |
| Free | $0 | 20K | 2 | none listed |
| Pro | $5 | 100K | 3 | $65 |
| Startup | $49 | 1.25M | 5 | $45 |
| Scale | $299 | 8M | 15 | $38 |
| Enterprise | custom | custom | custom | custom |

"Sonic text-to-speech: 1 credit per character, about 750 to 800 credits per minute of audio." No per-model rates are published. Pronunciation dictionaries exist (`pronunciation_dict_id`) with IPA (`<<...>>`) or sounds-like spelling; limits for Telugu and Hindi are not stated.

**Sources (checked 2026-11-08).**
- https://docs.cartesia.ai/enterprise/regional-endpoints
- https://www.cartesia.ai/india
- https://www.cartesia.ai/legal/terms
- https://www.cartesia.ai/legal/privacy
- https://www.cartesia.ai/legal/dpa
- https://docs.cartesia.ai/enterprise/zero-data-retention
- https://docs.cartesia.ai/build-with-cartesia/tts-models/latest
- https://docs.cartesia.ai/build-with-cartesia/tts-models/older-models
- https://docs.cartesia.ai/api-reference/tts/websocket
- https://docs.cartesia.ai/build-with-cartesia/capability-guides/tts-output-audio-format
- https://docs.cartesia.ai/use-the-api/compare-tts-endpoints
- https://docs.cartesia.ai/build-with-cartesia/capability-guides/custom-pronunciations
- https://cartesia.ai/pricing
- https://trust.cartesia.ai/subprocessors (the page did not render its list through my fetch, so the sub-processor list is `UNVERIFIABLE`)

**Verdict.**
- "Cartesia Sonic-2" as a current model: `CHANGED`. It was sunset; the current name is `sonic-3.6`.
- India region offered: `CONFIRMED` as an Enterprise-only dedicated deployment, with no public URL. The default endpoint is `REFUTED` as India-bound; it routes to the closest endpoint and the docs do not say where that is.
- Telugu and Hindi on current Sonic: `CONFIRMED`.
- WebSocket and output formats: `CONFIRMED`.
- Word timestamps for Telugu and Hindi: `UNVERIFIABLE`.
- Price: `CONFIRMED` (1 credit per character; tiers above).

**Impact on the specs.** Docs 09:114, 11:8 and 11:12 must be updated. FR-08 scope is unaffected: benchmarks send synthetic text only, and Cartesia stays out of failover. Because the default endpoint is not India-bound, even owner-typed text in the Call Lab (FR-08 scope note 4) can leave India unless an Enterprise India deployment is contracted. That belongs in the founder decision already listed in the scope notes.

**Proposed ruling (PR-V2-06, Chief Architect).** Replace "Sonic-2" with `sonic-3.6` in the spec corrections. Pin the benchmark to the dated snapshot `sonic-3.6-2026-08-27`. Keep Cartesia to synthetic text in Phase 0. Treat the India deployment as unavailable until an Enterprise agreement exists. Any Telugu or Hindi word-timestamp use requires a test first.

---

## Q7. Google Speech-to-Text v2: Chirp 2 and Chirp 3 in `asia-south1`

**Claim or question.** Doc 08:15 and 09:98 fall back to "Google Cloud Speech-to-Text Chirp 2 (`asia-south1` Mumbai)". Doc 12:100 sets `asia-south1-speech.googleapis.com`.

**What the official sources say.**

*Chirp 2:* regional table: `us-central1`, `europe-west4`, `asia-southeast1`, each "Private GA". `asia-south1` is not listed. The page's streaming-supported languages list has 16 codes (`en-IN` is the only Indian locale; `te-IN` and `hi-IN` are not in it). Release notes, 2025-01-27: GA "in the Chirp 2 model in `asia-southeast1`, `us-central1`, and `europe-west4`".

*Chirp 3:* regional table on the model page: "`us (multi-region)` GA", "`eu (multi-region)` GA", "with more planned". Language table: `hi-IN` GA, `te-IN` Preview. StreamingRecognize is supported, per the page and the 2025-10-13 GA note. Release notes, 2025-11-13: "Speech-to-Text has just launched `chirp_3` in public preview for the regions `asia-south1`, `europe-west2`, `europe-west3` and `northamerica-northeast1`." That is the only mention of `asia-south1` in the release notes (newest entry 2025-11-13). Agent Assist's Chirp 3 page excludes `asia-south1`. The current model page and language table do not list it.

*Supported-languages table, parsed from the raw page (1,564 rows):* `asia-south1` has exactly one row, `en-US` with `telephony_short`. There is no `te-IN` or `hi-IN` row at `asia-south1` for any model. `hi-IN` and `te-IN` `chirp_3` rows exist only under `us` and `eu`. `chirp` and `chirp_2` rows exist under `asia-southeast1`, `europe-west4` and `us-central1`. `global` has `long`, `short` and, for Hindi, `telephony` models; it is not India-bound.

*Authoritative availability:* the Locations API, which needs authentication: "To understand the availabilities, use the Locations API." I did not call it (the brief forbids credentials).

*Endpoint:* code samples use `f"{REGION}-speech.googleapis.com"`.

**Sources (checked 2026-11-08).**
- https://docs.cloud.google.com/speech-to-text/docs/models/chirp-2
- https://docs.cloud.google.com/speech-to-text/docs/models/chirp-3
- https://docs.cloud.google.com/speech-to-text/docs/speech-to-text-supported-languages (raw table parsed; the `v2/docs/` URL returned the same table)
- https://docs.cloud.google.com/speech-to-text/docs/locations
- https://docs.cloud.google.com/speech-to-text/docs/release-notes
- https://docs.cloud.google.com/agent-assist/docs/transcription-with-chirp3

**Verdict.**
- Chirp 2 in `asia-south1`: `REFUTED`.
- Chirp 2 streaming for `te-IN` and `hi-IN`: `REFUTED` on the model page's streaming list.
- Chirp 3 in `asia-south1` for `te-IN` and `hi-IN`: `UNVERIFIABLE`. One release note claims a public preview in the region, but no current table shows it; Telugu is itself Preview. Only the Locations API can answer.

**Impact on the specs.** Doc 08:15, 09:98 and 12:100, and Doc 12:23's "Mumbai Chirp-2 Fallback", cannot stand. A public-preview region and a Preview language would be a weak failover even if the Locations API confirms them.

**Proposed ruling (PR-V2-07, Chief Architect).** Remove Chirp 2 from every fallback reference. Do not name Chirp 3 as a fallback unless a Locations API call (a free read-only call, using the founder's credentials under an approved task) shows `chirp_3` with `te-IN` and `hi-IN` in `asia-south1`, and a measured test passes. Until then, the ASR fallback column is the table at the end of this file.

---

## Q8. Google Cloud Text-to-Speech in `asia-south1`

**Claim or question.** Doc 08:17 falls back to "Google Cloud TTS (`asia-south1` Mumbai)".

**What the official sources say.** The endpoints page, read from the raw HTML:
- The Asia Pacific availability table has a column "Mumbai, India (asia-south1)", and every model row is blank there (Gemini 2.5 Flash TTS, Gemini 2.5 Pro TTS, Chirp 3: HD voices, Chirp 3: Instant Custom Voice). Check marks appear only under Tokyo and Singapore for the Chirp 3 rows.
- The endpoint override table lists only EU (`https://eu-texttospeech.googleapis.com`), US (`https://us-texttospeech.googleapis.com`) and US Central1 ("Only Neural2 voices are available from these endpoints").
- Data boundary sentence: "your data at-rest and in-use stay within the regional or continental boundaries of Europe or the USA, respectively." India is not mentioned.

Chirp 3 HD page: regions `global`, `us`, `eu`, `asia-southeast1`, `europe-west2`, `asia-northeast1`; `asia-south1` is not listed. Gemini-TTS page: Cloud TTS regions `global`, `us`, `eu`, and for Flash `northamerica-northeast1`; no Asian region.

Voices for `te-IN` (voice list table): 30 `te-IN-Chirp3-HD-*` voices and `te-IN-Standard-A` to `D`. For `hi-IN`: 30 `hi-IN-Chirp3-HD-*`, `hi-IN-Neural2-A` to `D`, `hi-IN-Standard-A` to `F`, `hi-IN-Wavenet-A` to `F`. None is documented as served from an India endpoint.

**Sources (checked 2026-11-08).**
- https://docs.cloud.google.com/text-to-speech/docs/endpoints (raw table read)
- https://docs.cloud.google.com/text-to-speech/docs/chirp3-hd
- https://docs.cloud.google.com/text-to-speech/docs/gemini-tts
- https://docs.cloud.google.com/text-to-speech/docs/list-voices-and-types (raw table parsed)
- https://docs.cloud.google.com/text-to-speech/docs/release-notes

**Verdict.** `asia-south1` regional endpoint with in-India processing: `REFUTED` for every model on Google's table. te-IN and hi-IN voices exist: `CONFIRMED`, but none is documented in India.

**Impact on the specs.** Doc 08:17's Google TTS fallback cannot be used under FR-02.

**Proposed ruling (PR-V2-08, Chief Architect).** Remove Google Cloud TTS from Doc 08:17's fallback. Treat any Google TTS use as out of FR-02 scope unless a future dated Google page lists `asia-south1` with Telugu and Hindi voices.

---

## Q9. Open-weight TTS models

**Claim or question.** Docs 08:17, 08:41, 09:115 and 11:13 name `Orpheus-Indic-3B`, `svara-TTS`, `Indic-Parler-TTS` and `F5-TTS-Indic`. Doc 11:45 assumes LoRA `target_modules=["q_proj", "v_proj", "k_proj", "out_proj"]`.

**What the official sources say.** Data below comes from the Hugging Face API and model pages. "Gated (auto)" means you must accept conditions and share Hugging Face contact details before files are served.

| Spec name | Real repo ID | Exists under spec name? | Licence and commercial use | Languages (te / hi / en) | Gated | Last update | Published latency or hardware |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `Orpheus-Indic-3B` | none under that name. Closest official: `canopylabs/3b-hi-ft-research_release` | No | Card: Apache-2.0. Collection text: "Beta Release of multilingual models". Base: Llama-3.2-3B (see licence note) | Hindi only (`hi`); no Telugu repo found | Gated (auto) | 2025-04-09 | "~200ms streaming latency for realtime applications, reducible to ~100ms with input streaming"; no hardware figures |
| `svara-TTS` | `kenpath/svara-tts-v1` | Yes | Card: Apache-2.0 | 19 languages including `te`, `hi`, `en` (Indian English) | No | 2025-10-27 | Card: "low-latency on commodity GPUs/CPUs", no numbers. Inference repo: "NVIDIA GPU with 16GB+ VRAM (recommended: 24GB+)"; 24 kHz PCM |
| `Indic-Parler-TTS` | `ai4bharat/indic-parler-tts` (also `-pretrained`) | Yes (lower-case repo name) | Card: "permissively licensed under the Apache 2.0 license" | 21 listed including Telugu (speakers "Prakash, Lalitha, Kiran"), Hindi, English | Gated (auto) | 2026-10-06 | None published. Sample rate not stated on card |
| `F5-TTS-Indic` | none under that name. Closest: `ai4bharat/IndicF5` | No | Card: MIT. README states no licence; training base not stated (see note) | 11 languages including `te`, `hi` | Gated (auto) | 2026-10-06 | None published; 24 kHz in example; needs reference audio plus its transcript for each call |
| Not in spec, noted | `SPRINGLab/F5-Hindi-24KHz` | n/a | Card: CC-BY-4.0 | Hindi only | No | 2025-01-01 | None |
| Not in spec, noted | `bodhan-ai/indic-speak` (AI4Bharat's IndicF5 card recommends a model named Indic-Speak; this is the repository by that name, and its citation lists Bodhan AI and AI4Bharat) | n/a | Custom "Indic Open Model License v1.0" (conditions below). Base: Llama-3.2-3B | 23 languages; `te`, `hi`, `en` listed "Production" tier | Gated (auto) | 2026-09-07 | "~200 ms" to first audio; 24 kHz; no hardware figures; needs transformers v5 |

Name-check evidence for the two non-existent names: Hugging Face search for `Orpheus-Indic` returns only three community repos (for example `prasadvittaldev/orpheus-3b-tts-telugu-indic-male-indian-ft`, 0 downloads); `canopylabs/Orpheus-Indic-3B` returns HTTP 401 (Hugging Face's response for a missing or private repo). Search for `F5-TTS-Indic` returns zero results. No `canopylabs` repo in Telugu was found; the language-specific repositories I found in its multilingual collection cover Hindi, Korean, French, German, Mandarin and Spanish/Italian.

**Licence notes (these affect commercial use).**
- `canopylabs/orpheus-3b-0.1-ft` is tagged Apache-2.0 but its base model is `meta-llama/Llama-3.2-3B-Instruct`, and `canopylabs/3b-hi-pretrain-research_release` is tagged `llama3.2`. `kenpath/svara-tts-v1` is tagged Apache-2.0 and built from `canopylabs/3b-hi-ft-research_release`. The Llama 3.2 Community License says: "If you use the Llama Materials or any outputs or results of the Llama Materials to create, train, fine tune, or otherwise improve an AI model, which is distributed or made available, you shall also include "Llama" at the beginning of any such AI model name", and requires "Built with Llama" to be displayed. The model cards do not address this. Legal review is needed before commercial use.
- F5-TTS: "Our code is released under MIT License. The pre-trained models are licensed under the CC-BY-NC license due to the training data Emilia". `ai4bharat/IndicF5` is tagged MIT, but its card and README do not say whether it was fine-tuned from those CC-BY-NC weights. If it was, the MIT tag would not be safe to rely on. Confirm with AI4Bharat before use.
- Bodhan's Indic Open Model License deed (full text was not readable; it returned 401 without login): "Self-host it — power your own product or service with it, commercial or not." But "if you're going to run it as an API or hosted service that other people or companies call directly, that needs Bodhan AI's written sign-off first". It also forbids "robocalls, auto-dialers, or voice-phishing scams" and "deepfakes or voice clones of real people without their consent", and needs a separate licence above "500M+" monthly active users or "$250M+" annual revenue. Arohha's outbound calling (Doc 09:77) must be reviewed against the robocall clause.

**Which can take LoRA with Doc 11:45's `target_modules`?**

| Model family | Attention module names (source code) | Doc 11:45 list (`q_proj`, `v_proj`, `k_proj`, `out_proj`) |
| :--- | :--- | :--- |
| Parler-TTS (`ai4bharat/indic-parler-tts`) | `ParlerTTSAttention`: `k_proj`, `v_proj`, `q_proj`, `out_proj` | All four match. |
| Orpheus / svara (Llama-3.2-3B base) | `LlamaAttention`: `q_proj`, `k_proj`, `v_proj`, `o_proj`. Canopy's own `finetune/lora.py` uses `["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "down_proj", "up_proj"]` with rank 32, alpha 64 and `use_rslora=True` | Three match, `out_proj` does not exist. PEFT raises only if nothing matches, so `out_proj` is silently skipped and the output projection gets no adapter. |
| F5-TTS / IndicF5 | `to_q`, `to_k`, `to_v`, `to_out` in `src/f5_tts/model/modules.py`; no `*_proj` names in that module | None match. PEFT raises `NoMatchingPeftModuleError` ("Target modules ... not found in the base model") if nothing else in the model matches. F5's documented tuning path is full finetune, with no LoRA guide published. |

Published LoRA material for svara: card says "LoRA-friendly"; the launch post lists a "practical LoRA path for fast speaker/domain adaptation" as future work. No step-by-step guide exists. Orpheus README: "can additionally run any kind of huggingface compatible process like Lora"; finetune script includes the module list above.

**Sources (checked 2026-11-08).**
- https://huggingface.co/canopylabs/orpheus-3b-0.1-ft
- https://huggingface.co/canopylabs/3b-hi-ft-research_release
- https://huggingface.co/canopylabs/3b-hi-pretrain-research_release
- https://huggingface.co/collections/canopylabs/orpheus-multilingual-research-release
- https://github.com/canopyai/Orpheus-TTS
- https://raw.githubusercontent.com/canopyai/Orpheus-TTS/main/finetune/lora.py
- https://huggingface.co/kenpath/svara-tts-v1
- https://huggingface.co/kenpath/svara-tts-voiceclone-beta
- https://huggingface.co/blog/kenpath/svara-tts-open-multilingual-speech-for-india
- https://github.com/Kenpath/svara-tts-inference
- https://huggingface.co/ai4bharat/indic-parler-tts
- https://raw.githubusercontent.com/huggingface/parler-tts/main/parler_tts/modeling_parler_tts.py
- https://huggingface.co/ai4bharat/IndicF5
- https://github.com/AI4Bharat/IndicF5
- https://huggingface.co/SPRINGLab/F5-Hindi-24KHz
- https://github.com/SWivid/F5-TTS
- https://raw.githubusercontent.com/SWivid/F5-TTS/main/src/f5_tts/model/modules.py
- https://huggingface.co/bodhan-ai/indic-speak
- https://raw.githubusercontent.com/huggingface/transformers/main/src/transformers/models/llama/modeling_llama.py
- https://raw.githubusercontent.com/huggingface/peft/main/src/peft/tuners/tuners_utils.py
- https://dev.meta.ai/llama/llama3_2/license
- Hugging Face API: `https://huggingface.co/api/models/<repo>` and `https://huggingface.co/api/models?search=...`

**Verdict.**
- `Orpheus-Indic-3B`: `REFUTED` as a model name.
- `svara-TTS`: `CONFIRMED` as `kenpath/svara-tts-v1`.
- `Indic-Parler-TTS`: `CONFIRMED` as `ai4bharat/indic-parler-tts`.
- `F5-TTS-Indic`: `REFUTED` as a model name; closest is `ai4bharat/IndicF5`.
- Doc 11:45 target modules: `REFUTED` for Orpheus (`o_proj`) and F5-TTS; `CONFIRMED` for Parler-TTS.

**Impact on the specs.** Docs 08:17, 08:41, 09:100, 09:115, 11:13 and 11:36-45 name models that must be changed. Doc 10:85's `ORPHEUS_INDIC_3B_OPEN` enumeration, Doc 12:27 and Doc 12:99's `MUMBAI_OPEN_TTS_ORPHEUS_URL` follow. FR-05 stands: LoRA training targets open-weight models only. Which open-weight model gets the LoRA investment depends on licence review and measured Telugu quality.

**Proposed ruling (PR-V2-09, founder for licence, Chief Architect for names).** Replace `Orpheus-Indic-3B` with `kenpath/svara-tts-v1` as the LoRA candidate, subject to legal review of the Llama lineage. Keep `ai4bharat/indic-parler-tts` as the second candidate; its Apache-2.0 licence is the cleanest here, and Doc 11:45's module names work for it. Drop `F5-TTS-Indic` from Track B, with `ai4bharat/IndicF5` not to be used unless AI4Bharat confirms its training lineage. Correct Doc 11:45 to: per-family `target_modules`, with `q_proj`, `k_proj`, `v_proj`, `o_proj` for Llama-based models and `q_proj`, `k_proj`, `v_proj`, `out_proj` for Parler-TTS, and `to_q`, `to_k`, `to_v`, `to_out` only if F5 is ever used. Licence review goes to Legal/Founder before any commercial LoRA training. No paid GPU work happens in Phase 0 (FR-11).

---

## Q10. `Whisper-Large-v3-Turbo` and `Whisper-Large-v3-Turbo-Indic`

**Claim or question.** Doc 08:15: "Self-Hosted Whisper-Large-v3-Turbo-Indic". Doc 09:98: "Self-Hosted Whisper-Indic". If the Indic variant does not exist, name real open-weight options for te-IN and hi-IN streaming ASR.

**What the official sources say.**

`openai/whisper-large-v3-turbo` exists: MIT licence, not gated, last update 2024-10-04, language tags include `hi` and `te`. The card documents chunked inference ("a chunk length of 30-seconds is optimal") and contains no streaming documentation.

`Whisper-Large-v3-Turbo-Indic`: Hugging Face search for the exact name and for "whisper turbo indic" returns zero results.

Real open-weight options (none of these cards documents low-latency streaming with partial results for Telugu; none publishes 8 kHz telephony performance):

| Repo ID | Licence | Languages | Gated | Last update | Streaming documented? | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `ai4bharat/indic-conformer-600m-multilingual` | MIT | 22 Indian languages including `te`, `hi` | Gated (auto) | 2026-10-08 | No. Card example: `model(wav, "hi", "ctc")`; 16 kHz | Card recommends the newer Indic-Transcribe. Hindi WER 13.2 on Vaani-Benchmark-V1.0 is the only published figure |
| `ai4bharat/indicconformer_stt_te_hybrid_ctc_rnnt_large` and `..._hi_...` | MIT | Telugu; Hindi | Gated (auto) | 2024-11-04 | No | NeMo; needs AI4Bharat's NeMo fork (`nemo-v2`); 16 kHz |
| `openai/whisper-large-v3-turbo` | MIT | Multilingual including `hi`, `te` | No | 2024-10-04 | No (30-second chunks) | Streaming would need a separate wrapper |
| `Oriserve/Whisper-Hindi2Hinglish-Apex` | Apache-2.0 | `en`, `hi` (Hinglish) | No | 2025-10-29 | No | Hindi and Hinglish only; based on whisper-large-v3-turbo |
| `vasista22/whisper-telugu-large-v2` | Apache-2.0 | `te` | No | 2023-04-24 | No | Older large-v2 model |
| `bodhan-ai/indic-transcribe-core`, `bodhan-ai/indic-transcribe-flex` | Indic Open Model License v1.0 (custom; base `nvidia/canary-1b-v2` has its own terms) | 25 and 27 languages including `te`, `hi` | Gated (auto) | 2026-09-17 and 2026-09-23 | No. Flex card: "Streaming is not available in `pro`. Use Indic-Transcribe-lite for real-time use." No `indic-transcribe-lite` repo was found (HF API 401; search returned zero) | 16 kHz; "77x realtime, 9.2 GiB of GPU memory" for batch long-form audio, GPU not named |

**Sources (checked 2026-11-08).**
- https://huggingface.co/openai/whisper-large-v3-turbo
- https://huggingface.co/ai4bharat/indic-conformer-600m-multilingual
- https://huggingface.co/ai4bharat/indicconformer_stt_te_hybrid_ctc_rnnt_large
- https://huggingface.co/Oriserve/Whisper-Hindi2Hinglish-Apex
- https://huggingface.co/vasista22/whisper-telugu-large-v2
- https://huggingface.co/bodhan-ai/indic-transcribe-core
- https://huggingface.co/bodhan-ai/indic-transcribe-flex
- Hugging Face API search: `https://huggingface.co/api/models?search=...`

**Verdict.**
- `Whisper-Large-v3-Turbo`: `CONFIRMED`, as `openai/whisper-large-v3-turbo`, MIT.
- `Whisper-Large-v3-Turbo-Indic`: `REFUTED`. It does not exist.

**Impact on the specs.** Doc 08:15, 09:98. Any India-hosted open-weight ASR fallback is a build, not a download: a streaming server with incremental decoding, then measurement on Telugu at 8 kHz. No model card gives us those numbers.

**Proposed ruling (PR-V2-10, Chief Architect).** Remove `Whisper-Large-v3-Turbo-Indic`. List `ai4bharat/indic-conformer-600m-multilingual` (MIT) as the first self-hosted ASR candidate and `openai/whisper-large-v3-turbo` (MIT) as the second, both to be wrapped for streaming and measured on 8 kHz Telugu and Hindi before any fallback claim. No GPU work in Phase 0 (FR-11).

---

## Q11. `Qwen-2.5-32B-Instruct-AWQ` on vLLM

**Claim or question.** Docs 08:16 and 08:40: "Self-Hosted vLLM `Qwen-2.5-32B-Instruct-AWQ`". Does it exist, what is its licence, does current vLLM support AWQ?

**What the official sources say.**
- `Qwen/Qwen2.5-32B-Instruct-AWQ` exists. The spec's hyphenated name differs slightly from the repo name. Apache-2.0 ("license: apache-2.0", with the repo's LICENSE link), so commercial use is allowed under Apache-2.0. Not gated. Last update 2024-10-09. "AWQ-quantized 4-bit instruction-tuned 32B Qwen2.5 model".
- Languages: tagged `en`; the card says "**Multilingual support** for over 29 languages, including Chinese, English, French, Spanish, Portuguese, German, Italian, Russian, Japanese, Korean, Vietnamese, Thai, Arabic, and more." Hindi and Telugu are not named.
- Latency or hardware: the card links to a speed benchmark page; that URL returned HTTP 404 when checked, so GPU and throughput figures are `UNVERIFIABLE` from it.
- vLLM: the AutoAWQ docs page (dated June 18, 2026; stable docs read 2026-11-08) shows `--quantization auto_awq` and `quantization="auto_awq"`, opens with a warning that "The `AutoAWQ` library is deprecated", and says the functionality moved to `llm-compressor`. vLLM's quantization README still lists AutoAWQ among supported formats.
- AutoAWQ repo: "archived by the owner on May 11, 2025", "AutoAWQ is officially deprecated and will no longer be maintained."
- vLLM RFC #30136 (closed 2026-06-12): AWQ code is kept, "to be deprecated later, too many models exist though --- autoawq no longer maintained".

**Sources (checked 2026-11-08).**
- https://huggingface.co/Qwen/Qwen2.5-32B-Instruct-AWQ
- https://docs.vllm.ai/en/stable/features/quantization/auto_awq/
- https://github.com/vllm-project/vllm/blob/main/docs/features/quantization/README.md
- https://github.com/casper-hansen/AutoAWQ
- https://github.com/vllm-project/vllm/issues/30136
- https://qwen.readthedocs.io/en/latest/benchmark/speed_benchmark.html (returned 404)

**Verdict.** Model exists under `Qwen/Qwen2.5-32B-Instruct-AWQ`: `CONFIRMED`. Apache-2.0: `CONFIRMED`. Loadable by current vLLM with AWQ: `CONFIRMED`, with a deprecation warning, and vLLM's own RFC marks its AWQ code "to be deprecated later" with no date. Hindi and Telugu quality: `UNVERIFIABLE`, not named on the card.

**Impact on the specs.** The name is close enough, and the path works today, but AWQ is on a deprecation path. Doc 08:16's Tier-2 LLM fallback is untested for Telugu and Hindi. This is outside the speech layer; it should be weighed alongside P0-V1 and P0-V6.

**Proposed ruling (PR-V2-11, Chief Architect).** Record the repo ID as `Qwen/Qwen2.5-32B-Instruct-AWQ` with `--quantization auto_awq`, and flag AWQ's deprecation so vLLM upgrades are pinned and tested. Require a Telugu and Hindi evaluation before this model counts as a working LLM fallback.

---

## What I could not verify

1. Sarvam's DPA and sub-processor list (request-only, NDA for most documents; contact is outside this brief). Whether API speech inference is India-only under contract. Whether a self-serve account counts as an "Indian customer" or "business offering".
2. Whether Realtime is enabled for the founder's Sarvam key (beta, "account not enabled").
3. Whether Sarvam bills silence inside a stream, how "character" is counted for Indic scripts, and whether `language_code=auto` adds 10% (the FAQ uses old plan names).
4. Whether `mulaw` and `alaw` work on the TTS WebSocket for `bulbul:v4-flash`, and whether `dict_id` works with it (the docs conflict).
5. Doc 02:81's `10:30` and `1500` number forms on `transcribe`, and number handling on Telugu.
6. Every latency in Doc 02 §1. Vendor figures (Saaras "<250ms", Bulbul v4 Flash "under 250 ms", Cartesia "sub-90ms") are unmeasured claims, and no vendor figure matches Doc 02's targets.
7. Chirp 3 in `asia-south1` for `te-IN` and `hi-IN` (needs the Locations API, which needs credentials).
8. Cartesia's India endpoint URL and terms (Enterprise only); Cartesia's sub-processor list (page did not render); word timestamps for Telugu and Hindi.
9. IndicF5's training lineage; the full Bodhan licence text (401 without login); the Qwen speed benchmark page (404).
10. Whether any self-hosted model meets the latency targets, and how any model performs on 8 kHz telephony audio in Telugu or Hindi.
11. Azure Speech and AWS Transcribe figures below are documentation-only; neither has been tested, and Azure is not an approved vendor.

---

## Fallback confirm-or-replace table

A fallback counts as "working India-based fallback" only if it exists, has an India processing path, and has been shown to work for that layer. **Today, none of the speech fallbacks has been shown to work, so the honest answer for the ASR and TTS layers is that no working India-based fallback exists yet. Under FR-02, if Sarvam fails, the call goes to a human under Doc 08 §2 (`fallback_human_e164`).**

Candidates below are documentation-only unless stated. Azure Speech is a new vendor needing founder approval (it also runs in Central India, where Sarvam's production is hosted, so the failure domains are correlated). AWS Mumbai stays behind mocks in Phase 0 (FR-10). Self-hosted options need paid GPUs, which FR-11 excludes from Phase 0.

| Spec location | Layer | Named fallback | Verdict | Replacement or candidate | Working India-based fallback exists for this layer? |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Doc 08 §1 row 2 (08:15) | ASR | Google Cloud STT Chirp 2 (`asia-south1`) | REPLACE | First candidate: Amazon Transcribe streaming in `ap-south-1` (`te-IN` and `hi-IN` documented; endpoint `transcribestreaming.ap-south-1.amazonaws.com` exists; needs AWS AI-services opt-out, because the FAQ says "Some portion of content processed by Amazon Transcribe may be stored in another AWS region"). Second: Azure Speech real-time in `centralindia` (`te-IN`, `hi-IN` real-time; "Azure Speech stores and processes speech data in the region where you create your resource"). Chirp 3 only if the Locations API proves `te-IN` and `hi-IN` in `asia-south1` | No. None measured; no India-processing path built. FR-02 sends the call to a human |
| Doc 08 §1 row 2 (08:15) | ASR | Self-Hosted Whisper-Large-v3-Turbo-Indic (`ap-south-1` GPU) | REPLACE | `ai4bharat/indic-conformer-600m-multilingual` (MIT, te/hi, no documented streaming) then `openai/whisper-large-v3-turbo` (MIT), wrapped for streaming | No. Named model does not exist; replacements unbuilt and unmeasured |
| Doc 08 §1 row 4 (08:17) | TTS | Self-Hosted `Indic-Parler-TTS` (AWS Mumbai GPU) | CONFIRM | Keep `ai4bharat/indic-parler-tts` (Apache-2.0, te/hi/en, gated). No published latency or hardware figures, not yet deployed | No. Model exists; not deployed or measured |
| Doc 08 §1 row 4 (08:17) | TTS | Self-Hosted `Orpheus-Indic-3B` (AWS Mumbai GPU) | REPLACE | `kenpath/svara-tts-v1` (Apache-2.0 tag, 19 languages including te/hi/en, Llama lineage needs legal review). Alternative: `bodhan-ai/indic-speak` (custom licence with hosting and robocall conditions) | No. Named model does not exist; replacements undeployed and unmeasured |
| Doc 08 §1 row 4 (08:17) | TTS | Google Cloud TTS (`asia-south1`) | REPLACE | Azure Speech neural TTS in `centralindia` (`te-IN-ShrutiNeural`, `te-IN-MohanNeural`, `hi-IN` neural voices; "Microsoft doesn't retain or store the text that you provide with the real-time synthesis text to speech API"). Amazon Polly cannot replace it for Telugu; it has no Telugu voice | No. Mumbai is blank for every Google model; replacement unapproved and unmeasured |
| Doc 09 A02 (09:98) | ASR | Google Chirp 2 Mumbai (`asia-south1`) | REPLACE | Same as row 1 | No. As row 1 |
| Doc 09 A02 (09:98) | ASR | Self-Hosted Whisper-Indic Mumbai (`ap-south-1`) | REPLACE | Same as row 2 | No. As row 2 |
| Doc 09 A02 (09:100) | TTS | Self-Hosted Open-Weight `Orpheus-Indic-3B` Mumbai GPU | REPLACE | Same as row 4 | No. As row 4 |
| Doc 09 A02 (09:99), Doc 08:16 | LLM (Q11; Vertex rows belong to P0-V1) | Self-Hosted vLLM `Qwen-2.5-32B` Mumbai GPU | CONFIRM | Keep `Qwen/Qwen2.5-32B-Instruct-AWQ` with `--quantization auto_awq`; AWQ deprecated and on a removal path; needs Telugu and Hindi evaluation | No. Model and loader exist; not deployed or measured for this layer |
