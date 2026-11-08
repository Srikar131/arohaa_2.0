# Vendor check 03: LiveKit, Pipecat, Krisp and turn detection

**Brief:** `engineering/briefs/P0-V3-realtime-media.md`
**Owner:** Role 06 (Senior Voice AI Engineer)
**All sources checked on:** 2026-11-08

This is a read-only documentation and source-code check. Nothing was run or measured. Every number in this file is either a published vendor figure, labelled as such, or a constant read from source code. None of them is a measurement of our pipeline. The measurements still needed are listed in the final section.

## Summary

1. **`Diversion` and `History-Info` reach the application, but LiveKit does not route on them.** With `include_headers: SIP_ALL_HEADERS` on the inbound trunk they appear as participant attributes `sip.h.diversion` and `sip.h.history-info`, and the `lk.sip.GetRemoteHeaders` RPC returns them directly. Dispatch rules cannot see any header value, so LiveKit cannot pick a room or dispatch rule from them. The tenant lookup has to happen in our worker, after the SIP participant joins the room. LiveKit holds the 200 OK until the first audio track subscription, so the worker can do this while the caller is still hearing ringing. If a carrier sends the same header on several lines, LiveKit keeps one value per name, and which one depends on the access path.
2. **`CLEAR_BUFFER` does not exist.** The real signal is `AudioSource.clear_queue()` on the agent side, and Pipecat already calls it when an `InterruptionFrame` passes through. Pipecat also drains its own output queue. Nothing after that point can be flushed: encoded packets already in flight, the SFU, the SIP bridge mixer (designed to hold 3 to 5 frames, 60 to 100 ms), and the carrier. Doc 02:106's "under 15 ms" cannot describe the whole path.
3. **Nothing exposes playout position or RTP timestamps.** LiveKit audio frames carry no timestamps. Pipecat's documented method releases text timed from the TTS provider's word offsets, or in order behind the audio frames. Both only mean "handed to the transport", which runs ahead of what the caller has heard by the local queue depth. Our default voice, Sarvam Bulbul, has no word timestamps at all in Pipecat or in Sarvam's WebSocket API, so word-level truncation is not available on the default path.
4. **Pipecat is usable and current.** Latest release is v1.15.0 (2026-10-29), Python 3.11 or newer. The LiveKit transport ships. Sarvam ASR and TTS, Cartesia TTS, Vertex Gemini, Silero VAD and Krisp VIVA all have official Pipecat services. Pipecat has no LiveKit dispatch integration, so we must build the step that attaches a worker to a new SIP room, and its default Vertex location is `global`, which must be overridden (FR-02).
5. **Ducking needs custom code.** Pipecat's `VolumeFrame` and `VolumeGainFrame` apply in order with queued audio, so a duck issued during playback lands too late. A small custom gain stage is needed at the output write point, and the default 1000 ms LiveKit `AudioSource` queue must be cut sharply or the duck cannot reach the caller inside 120 ms.
6. **Krisp VIVA exists and offers 8 kHz telephony models, audio stays on our servers, but the licence terms require a live connection to Krisp's servers.** The Terms (Exhibit A) say the SDK is "designed to remain continuously connected to Krisp's servers" and that core features are "automatically disabled" without that connection. This conflicts with Doc 13:106's "zero outbound connections outside Indian regions" unless we get a ruling. Pricing is not public.
7. **"SmartTurn v2" is out of date and the 140 ms budget is not supported by published figures.** Current is Smart Turn v3.2 (BSD 2-clause), which takes 16 kHz input, and Pipecat resamples from 8 kHz for it. Published CPU inference is about 10 to 100 ms, and it only runs after the VAD silence window, which Pipecat recommends at 0.2 s. Telugu is not in the model's list of 23 languages (Hindi and English are).
8. **Telephony facts.** PCMA and PCMU are both supported, but G.711 is not passed through: the bridge decodes it and re-encodes Opus at 48 kHz for the room. SIP over TLS and SRTP (SDES only) are supported. Mutual TLS is not. 302 responses are not possible; SIP REFER is. A jitter buffer exists but is off by default and has no depth setting (fixed maximum latency of 60 ms when on).

## Versions read

| Component | Version read | Why this version |
| :--- | :--- | :--- |
| `livekit/sip` | Tag `v1.23.0` (commit `e73272d`, tagged 2026-11-03) | Latest tag on the date checked |
| `livekit/protocol` | Commit `fe8d6829960c` (module version `v1.53.2-0.20261029230905-fe8d6829960c`) | Pinned by `livekit/sip` v1.23.0 `go.mod` |
| `livekit/media-sdk` | Commit `078f077b642f` | Pinned by `livekit/sip` v1.23.0 `go.mod` |
| `emiago/sipgo` | `v1.5.0` | SIP parser used by `livekit/sip` (`go.mod`); only header parsing was read |
| `livekit/livekit` | Tag `v1.13.11` | Latest server tag; only the SFU forwarding loop was read |
| `livekit/python-sdks` | Tag `rtc-v1.2.1` | Latest `livekit` on PyPI is 1.2.1 |
| `livekit/rust-sdks` | `main` at commit `052f089` (2026-11-06) | Native source of `AudioSource`; only `webrtc-sys/src/audio_track.cpp` was read |
| `livekit/agents` | `main` at commit `1e352e4` (2026-11-08) | Read only to compare with Pipecat; our spec uses Pipecat |
| `pipecat-ai/pipecat` | Tag `v1.15.0` (published 2026-10-29) | Latest release; also the PyPI `pipecat-ai` latest |
| `pipecat-ai/smart-turn` | `main` at commit `4786657` (2026-01-29) | Repository head on the date checked |
| Docs | docs.livekit.io, docs.pipecat.ai, developers-docs.krisp.ai, krisp.ai, docs.sarvam.ai, rfc-editor.org, pkg.go.dev, docs.docker.com | Read 2026-11-08 |

**How the quotes were obtained.** Web pages and source files were read through a web reader that returns extracts rather than whole files, so quotes are short extracts and longer functions are described rather than copied. Quotes in code font or quotation marks are the extract as returned. Where an extract could not settle a point, the entry says so. Facts labelled *source only* come from reading the code at the version above and are not stated in vendor documentation.

---

## Q1. Does LiveKit SIP expose `Diversion` and `History-Info`, and can routing depend on them before the call is accepted?

**Claim or question.** Doc 02:42 ("Extracts SIP Diversion Header (<1.2ms Redis Tenant Lookup)", drawn inside the LiveKit cluster) and Doc 04:47-54 (the "Arohha LiveKit SIP Edge" parses `Diversion` / `History-Info` and does the Redis lookup before the worker starts).

**What the official source says.**

*Three ways the header reaches the application:*

1. Trunk option `include_headers`. The protocol enum comments read `SIP_NO_HEADERS = 0; // do not map any headers, except ones mapped explicitly`, `SIP_X_HEADERS = 1; // map all X-* headers to sip.h.x-* attributes` and `SIP_ALL_HEADERS = 2; // map all headers to sip.h.* attributes`. The docs table says "SIP_ALL_HEADERS (2): Map all headers to `sip.h.*` attributes." In `pkg/sip/types.go` at v1.23.0, `HeadersToAttrs` lowercases each header name and runs `attrs[livekit.AttrSIPHeaderPrefix+name] = h.Value()`, with the prefix defined as `AttrSIPHeaderPrefix = AttrSIPPrefix + "h."`. So the attribute names are `sip.h.diversion` and `sip.h.history-info`.
2. Explicit trunk map `headers_to_attributes`. The docs say "Each header must be configured on the trunk in advance, you can only map `X-*` headers" and the proto comment says "Map SIP X-* headers from INVITE to SIP participant attributes". The code at v1.23.0 is broader than the documentation (*source only*): the "Request mapping" loop in `HeadersToAttrs` maps any header name it is given, and `ValidateHeaderName(headerName, false)` in `livekit/sip_validation.go` has no `X-` restriction. `Diversion` and `History-Info` also pass the stricter check used for `headers` (they are not in `ForbiddenSipHeaderNames`). So `{"Diversion": "arohha.diversion"}` should work in code, but the documentation says otherwise, so this needs a local test (experiment E-01).
3. The `lk.sip.GetRemoteHeaders` RPC, sent by the agent to the SIP participant. Docs: "Call the `lk.sip.GetRemoteHeaders` RPC to read remote SIP headers directly, in a single call" and "as soon as the SIP participant joins." and "Using the RPC doesn't require configuring header mappings in advance, returns every header in one place" and "instead of waiting for attribute updates to arrive, and can read headers beyond the `X-*` set." In `pkg/sip/rpc.go`, `rpcGetHeaders` skips only the `getHeadersIgnore` list: route, record-route, via, supported, accept, allow, allow-events, content-type, content-length, content-encoding, content-disposition, cseq, event, expires, session-expires, min-se, max-forwards. Neither `diversion` nor `history-info` is in it.

For the dedicated-DID path (Doc 04 Priority 4), the dialled number is already an attribute: `sip.trunkPhoneNumber`, documented as "Phone number associated with SIP trunk. For inbound trunks, this is the number dialed in to by an end user."

*Timing.* Docs say attributes "arrive asynchronously" and to listen for `participant_attributes_changed`. In the source, attributes are computed before the join (`p.Attributes = HeadersToAttrs(p.Attributes, disp.HeadersToAttributes, disp.IncludeHeaders, c.cc, nil)`) and passed with `lksdk.WithExtraAttributes(partConf.Attributes)` and `room.LocalParticipant.SetAttributes(partConf.Attributes)`. The RPC methods are registered right after the bridge connects to the room (`createLiveKitParticipant` in `pkg/sip/inbound.go`).

*Repeated headers (source only).* The SIP parser keeps each header line as a separate object (`msg.AppendHeader(h)` in `sipgo/sip/parser.go`). `Diversion` and `History-Info` are unknown names, so they are stored as generic headers whose `Contents` is "The contents of the header, including any parameters." `Value()` returns that whole string, so parameters such as `;reason=no-answer;counter=1` survive, and a comma-separated list stays as one string. LiveKit then keeps one value per header name:

- `SIP_ALL_HEADERS`: the last line wins (`attrs[...] = h.Value()` overwrites in a loop).
- Explicit map: the first line wins (`headers.GetHeader(hdr)` returns the first match).
- `GetRemoteHeaders`: the last line wins (`out[h.Name()] = h.Value()`).

RFC 5806 §9.3.2 describes "the order of Diversion headers in a SIP message (top=last, bottom=first)", so with chained forwards the two paths can return different hops.

*Routing and the accept moment.*

- Dispatch and trunk matching use numbers, addresses, PIN and trunk IDs only. In `protocol/sip/sip.go`: `if len(info.InboundNumbers) != 0 && !slices.Contains(info.InboundNumbers, req.CallingNumber)`, `if len(info.Numbers) != 0 && !slices.Contains(info.Numbers, req.CalledNumber)`, `if !slices.Contains(info.TrunkIds, trunk.SipTrunkId)`, the PIN check, and for trunks `matchNumbers(call.From.User, tr.AllowedNumbers)`, `matchAddrMasks(call.SourceIp, ...)`, `num == call.To.User`. The request sent by `pkg/service/psrpc.go` carries `CallingNumber`, `CallingHost`, `CalledNumber`, `CalledHost`, `SrcAddress`, `Pin`, `NoPin`, `Call` and `ExtraAttributes`; `ExtraAttributes` is `c.dispatchAttributes()`, which holds only invite-time attributes.
- The dispatch rule docs describe rule types, trunk scoping, attributes, metadata and agent dispatch. A docs search found no page naming `Diversion` or `History-Info`, and no header-based matching.
- The SIP bridge does not send 200 OK until an audio track subscription exists. `inbound.go` comment: "For dispatches without pin, we first wait for LK participant to become available, and also for at least one track subscription. In the meantime we keep ringing." `waitSubscribe` runs before `acceptCallAndWaitForMedia`, with default `defaultRingingTimeout = 3 * time.Minute`, overridable by the trunk's `ringing_timeout` ("Max time for the caller to wait for track subscription.") and `ringing_timeout_status`. The fuse also breaks when another SIP participant joins (`participantJoin` in `room.go`).
- So a worker can join while the caller is ringing, read the headers, and only then publish audio (which triggers the 200 OK). Calling `lk.sip.EndCall` from the worker before answer ends the call with SIP 486 (the `close` default is `sip.StatusBusyHere`) (*source only*). Pipecat's LiveKit transport publishes its track inside `connect()`, so a stock Pipecat worker triggers the 200 OK as soon as it publishes.

**Sources (2026-11-08).**
- https://docs.livekit.io/telephony/accepting-calls/workflow-setup/
- https://docs.livekit.io/reference/telephony/sip-api/
- https://docs.livekit.io/reference/telephony/sip-participant/
- https://docs.livekit.io/telephony/accepting-calls/dispatch-rule/
- https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/types.go
- https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/rpc.go
- https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/inbound.go
- https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/room.go
- https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/participant.go
- https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/service/psrpc.go
- https://raw.githubusercontent.com/livekit/protocol/fe8d6829960c/protobufs/livekit_sip.proto
- https://raw.githubusercontent.com/livekit/protocol/fe8d6829960c/livekit/attrs.go
- https://raw.githubusercontent.com/livekit/protocol/fe8d6829960c/livekit/sip_validation.go
- https://raw.githubusercontent.com/livekit/protocol/fe8d6829960c/livekit/sip.go
- https://raw.githubusercontent.com/livekit/protocol/fe8d6829960c/sip/sip.go
- https://raw.githubusercontent.com/emiago/sipgo/v1.5.0/sip/parser.go
- https://raw.githubusercontent.com/emiago/sipgo/v1.5.0/sip/parse_header.go
- https://raw.githubusercontent.com/emiago/sipgo/v1.5.0/sip/headers.go
- https://www.rfc-editor.org/rfc/rfc5806.txt

**Verdict.**
- Application can read both headers: `CONFIRMED` (through `SIP_ALL_HEADERS` and the RPC; docs and source agree on those two, and the docs do not name either header).
- "LiveKit SIP extracts Diversion and does the tenant lookup" (Docs 02:42, 04:49-54): `REFUTED`. The bridge copies header strings; it does not parse them or call Redis.
- Dispatch rule or room selection based on these headers: `REFUTED`. No match condition reads them.
- Worker decision before 200 OK: `CONFIRMED` in source (*source only*; not documented as a feature; test in E-02).
- Whether Plivo delivers these headers at all: out of scope here, see P0-V4 Q4.

**Impact on the specs.** Doc 04 §2.1's priority parser is still right, but it runs in the worker, not in LiveKit. Doc 02:42 and Doc 04:49-54 describe the wrong component. Doc 04:68's `History-Info` example shows a single entry; real traffic may carry several entries or lines, and LiveKit keeps one value per header name. The Redis target of 1.2 ms (Doc 04:4) only covers the lookup itself; the wait for the worker to join and read the header sits on top of it and is unmeasured.

**Proposed ruling (Chief Architect, for Role 07's `sip_diversion_router.py`).** Tenant resolution runs in the worker. Trunks are created with `include_headers: SIP_ALL_HEADERS`. The worker calls `lk.sip.GetRemoteHeaders` first and falls back to the `sip.h.*` attributes, then applies Doc 04 §2.1 priority. Calls whose tenant cannot be resolved are ended before answer or handed to Doc 04 Priority 4 (dedicated DID). Dedicated-DID tenants are routed by the rule's `numbers` field or per-number trunks, which LiveKit does natively. No front SIP proxy is needed unless E-01 shows the header path does not work.

---

## Q2. LiveKit SIP self-hosting, security, codecs, transfer and jitter buffering

### Q2.1 What self-hosting requires

**Claim or question.** Doc 02:42 (SIP cluster), Doc 12:65-68 (LiveKit environment), FR-10 (LiveKit runs locally in Docker for Phase 0).

**What the official source says.**
- Docs: "Both SIP signaling port (`5060`) and media port range (`10000-20000`) must be accessible from the Internet."
- `livekit/sip` README: "The SIP service must also expose a public IP address for remote SIP peers to connect to." "The SIP service and the LiveKit server communicate over Redis." "sip_port: port to listen and send SIP traffic (default 5060)" "rtp_port: port to listen and send RTP traffic (default 10000-20000)". "The container must be run with host networking enabled."
- `pkg/config/config.go`: `Redis` is "required", as are `api_key`, `api_secret` and `ws_url`. Also configurable: `use_external_ip`, `nat_1_to_1_ip`, `media_use_external_ip`, `media_nat_1_to_1_ip`, `health_port`, `prometheus_port`, `hide_inbound_port`, `sip_trunk_ids`, `max_active_calls`, `max_cpu_utilization`, `udp_max_payload`. Defaults: `DefaultSIPPort` 5060, `DefaultSIPPortTLS` 5061, `DefaultRTPPortRange` 10000-20000 (*source only* for the defaults' names).
- UDP and TCP signaling always listen; TLS listens only when configured (`pkg/sip/server.go`).
- The README still says "At this time we support one rule `dispatchRuleDirect`"; the proto and docs list direct, individual and callee rules. The README is stale on this.
- Docker Desktop: "Host networking is supported on Docker Desktop version 4.34 and later", it "requires enabling the feature in Settings", and "Processes inside the container cannot bind to the IP addresses of the host". This affects the local Phase 0 stack on this Windows machine.

**Sources (2026-11-08).** https://docs.livekit.io/transport/self-hosting/sip-server/ · https://raw.githubusercontent.com/livekit/sip/v1.23.0/README.md · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/config/config.go · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/server.go · https://docs.docker.com/engine/network/drivers/host/

**Verdict.** `CONFIRMED`. Public IP, UDP 5060 (TCP and TLS as configured), RTP 10000-20000, Redis shared with the LiveKit server, and host networking.

**Impact on the specs.** For Phase 0, LiveKit SIP on this Windows machine needs Docker Desktop host networking enabled, or a narrowed `rtp_port` range with published ports. Its reachability from the public internet is irrelevant in Phase 0, since real calls are not allowed. For production, the EKS design in Doc 08:37 needs host networking or an equivalent UDP design on the nodes running SIP.

**Proposed ruling.** Record the ports, Redis and host-networking requirement in Role 08's infrastructure notes. Local experiments use a local SIP user agent and a narrowed RTP range. `mem_limit` applies per FR-14.

### Q2.2 TLS, SRTP and mutual TLS

**Claim or question.** Doc 02:38 "SIP over TLS + SRTP"; Doc 01:80 "Mutual TLS (mTLS) and SRTP encryption"; Doc 09:82 "mTLS/SRTP credentials and IP whitelist settings".

**What the official source says.**
- Docs: "LiveKit SIP supports secure trunking using Transport Layer Security (TLS) to encrypt signaling traffic." `media_encryption` is set to `SIP_MEDIA_ENCRYPT_ALLOW` or `SIP_MEDIA_ENCRYPT_REQUIRE`, and "By default, media encryption is turned off." Four SRTP profiles exist: `AES_CM_128_HMAC_SHA1_80`, `AES_CM_128_HMAC_SHA1_32`, `AES_256_CM_HMAC_SHA1_80`, `AES_256_CM_HMAC_SHA1_32` (`media-sdk/srtp/srtp.go`).
- Key exchange is SDES only (*source only*): `sdp/offer.go` handles `a=crypto` and produces `RTP/SAVP`, with no `a=fingerprint` or `a=setup` handling, so DTLS-SRTP is not supported.
- TLS server config (`pkg/config/config.go`, `pkg/sip/service.go`): `tls:` block with `port`, `port_listen`, `certs`, `min_version`, `max_version`, `cipher_suites`, `alpn`. The server `tls.Config` is built as `NextProtos`, `Certificates`, `KeyLogWriter` only. `ClientAuth` and `ClientCAs` are never set, and `TLSConfig` has no client-auth field. Go's documentation says for `Config.ClientAuth`: "The default is NoClientCert", meaning "no client certificate should be requested during the handshake". LiveKit's secure-trunking page does not mention mutual TLS.
- `ConfigureTLS` (`pkg/sip/tls.go`) turns on `InsecureSkipVerify` and installs a custom `VerifyPeerCertificate` that checks the chain but never the hostname: "SIP headers usually specify IP address instead of a hostname." Whether a client certificate is sent on our outbound TLS connections depends on `sipgo` handling of the shared config, which I did not trace.

**Sources (2026-11-08).** https://docs.livekit.io/telephony/features/secure-trunking/ · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/config/config.go · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/service.go · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/server.go · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/tls.go · https://raw.githubusercontent.com/livekit/media-sdk/078f077b642f/sdp/offer.go · https://raw.githubusercontent.com/livekit/media-sdk/078f077b642f/srtp/srtp.go · https://pkg.go.dev/crypto/tls

**Verdict.**
- SIP over TLS (Doc 02:38): `CONFIRMED`.
- SRTP (Doc 02:38): `CONFIRMED`, SDES only and off by default.
- Mutual TLS on inbound SIP (Docs 01:80, 09:82): `REFUTED` for LiveKit SIP. Source and docs show one-way TLS only.

**Impact on the specs.** Doc 01:80 and Doc 09:82 promise enterprise BYOT customers mTLS that LiveKit SIP cannot provide directly.

**Proposed ruling (Chief Architect; Founder if this is a promise to enterprise customers).** BYOT security is TLS with server certificate, SRTP `SIP_MEDIA_ENCRYPT_REQUIRE`, IP allowlisting by trunk (`allowed_addresses`) and, where supported, digest auth. If real mTLS is contractually required, terminate it at a front SIP proxy (a design addition with its own cost and latency, needing a separate review).

### Q2.3 Codecs (PCMA and PCMU) and passthrough

**Claim or question.** Doc 02:16 "PCMA/PCMU (G.711) passthrough".

**What the official source says.**
- `pkg/sip/media_codecs.go`: `defaultCodecs.SetEnabledMap` enables `dtmf.SDPNameOnly`, `g711.ALawSDPNameOnly`, `g711.ULawSDPNameOnly`, `g722.SDPNameOnly`, and leaves `amrwb.SDPNameOnly` false ("optional"; a code comment says AMR-WB is "temporarily blocked"). In `media-sdk`: `ALawSDPNameOnly` is `"PCMA"`, `ULawSDPNameOnly` is `"PCMU"`; G.722 is registered as `"G722"`. The docs call G.722 wideband: "wideband audio codecs such as G.722 out of the box."
- Selection (*source only*): on inbound calls LiveKit answers with the codec of highest priority among those offered (`SelectAudio(d.MediaDesc, false)`), and priorities are G.722 `-5`, PCMU `-10`, PCMA `-20`. So if a carrier offers both G.711 variants, PCMU is chosen; if G.722 is also offered, G.722 is chosen. The per-server YAML key is `codecs`; per-trunk the proto has `SIPMediaConfig.only_listed_codecs` and `codecs`.
- No passthrough (*source only*): the SIP-to-room path decodes the carrier codec, resamples (`msdk.ResampleWriter`, `RoomSampleRate = 48000`) and writes room audio via `msdk.FromSampleWriter[opus.Sample]`. The room-to-SIP path decodes Opus (`opus.Decode`), feeds PCM to a mixer, and re-encodes with `rtp.EncodePCMWithCodec`.
- Pipecat's input: `rtc.AudioStream(track)` is created without a sample rate, and the transport resamples each frame to `self.sample_rate`.

**Sources (2026-11-08).** https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/media_codecs.go · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/media_pipeline.go · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/room.go · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/media.go · https://raw.githubusercontent.com/livekit/media-sdk/078f077b642f/g711/alaw.go · https://raw.githubusercontent.com/livekit/media-sdk/078f077b642f/g711/ulaw.go · https://raw.githubusercontent.com/livekit/media-sdk/078f077b642f/g722/g722.go · https://raw.githubusercontent.com/livekit/media-sdk/078f077b642f/sdp/offer.go · https://docs.livekit.io/telephony/features/hd-voice/ · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/transports/livekit/transport.py

**Verdict.** PCMA and PCMU support: `CONFIRMED`. "G.711 passthrough": `REFUTED`. G.711 is transcoded to Opus at 48 kHz on the room leg, and the worker receives decoded PCM.

**Impact on the specs.** Doc 02:16, Doc 02:45 ("Raw 8kHz PCM Frames (20ms chunks)") and Doc 02:68 ("Streams 8kHz μ-law/PCM audio chunks back to SIP") do not match the media path. The 35 ms and 55 ms budgets for ingress and egress include a decode, a resample and an Opus encode that the document does not budget. Numbers remain unmeasured.

**Proposed ruling (Chief Architect).** Doc 02's diagram text is corrected: the worker receives decoded PCM at the pipeline sample rate from Opus 48 kHz, and returns PCM to `AudioSource`. The real Tier 1 cost is measured in E-08. PCMA, PCMU and G.722 stay enabled; codec priority is left to the SIP config unless a carrier forces otherwise (P0-V4).

### Q2.4 302 responses and call transfer

**Claim or question.** Doc 08:29 ("edge SIP dialplan immediately issues a `SIP 302 Moved Temporarily`"), Doc 13:92 (`SIP 302` to `fallback_human_e164`).

**What the official source says.**
- No 3xx response exists on the inbound path (*source only*): the status constants used in `pkg/sip/inbound.go` are 100, 180, 200, 400, 401, 403, 404, 405, 406, 407, 481, 486, 487, 491, 500, 501, 503. A trunk-configured `ringing_timeout_status` is passed through as a status code without validation, but no Contact redirect target is supplied (the Contact added is the server's own). The proto has `SIP_STATUS_MOVED_TEMPORARILY = 302` only as an enum value.
- Docs: REFER cold transfer through `TransferSIPParticipant` ("REFER is a SIP method that allows you to move an active session to another endpoint."), with parameters `participant_identity`, `room_name`, `transfer_to`, `play_dialtone`/`dialtone`, `ringing_timeout`, and warm transfer. "In order to successfully transfer calls, you must configure your provider trunks to allow call transfers." "Plivo SIP trunks support SIP REFER by default for both inbound and outbound calls." `transfer_to` must use `sip:+E164@<trunk-id>.zt.plivo.com` for Plivo, and Plivo blocks "Transfers to external SIP domains and private IP addresses." Source: `NewReferRequest`, `sendRefer` and `handleReferNotify` in `pkg/sip/protocol.go`.

**Sources (2026-11-08).** https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/inbound.go · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/protocol.go · https://raw.githubusercontent.com/livekit/protocol/fe8d6829960c/protobufs/livekit_sip.proto · https://docs.livekit.io/telephony/features/transfers/cold/ · https://docs.livekit.io/sip/

**Verdict.** 302 from LiveKit SIP: `REFUTED`. SIP REFER: `CONFIRMED`.

**Impact on the specs.** Doc 08:29 covers two failure types. If the SIP cluster does not answer, 302 cannot come from LiveKit by definition; it must come from the carrier (P0-V4 Q5). If the workers fail mid-call, the options are `TransferSIPParticipant` (REFER) or bridging through `CreateSIPParticipant`, not 302. Doc 13:92's 302 deliverable must be re-scoped.

**Proposed ruling (Chief Architect, with Role 07 and Role 08).** Bypass is two separate mechanisms: (1) carrier-side failover when our SIP edge is unreachable, subject to P0-V4; (2) worker-side `TransferSIPParticipant` or SIP bridge to `fallback_human_e164` when the SIP edge is alive but the AI path is down. The loop guard from Doc 08:30 stays and uses the headers from Q1.

### Q2.5 Jitter buffering

**Claim or question.** Doc 02:21 "RTP Egress Jitter Buffer ... 35 ms / 50 ms ... Direct RTP packetization".

**What the official source says (*source only*).** `pkg/config/config.go` has `EnableJitterBuffer bool yaml:"enable_jitter_buffer"` and `EnableJitterBufferProb float64 yaml:"enable_jitter_buffer_prob"`, with no default set in `Init`, so the buffer is off unless configured. `inbound.go` sets `jitterBuf: SelectValueBool(s.conf.EnableJitterBuffer, s.conf.EnableJitterBufferProb)`. When on, `rtp.HandleJitter` wraps both directions (`pkg/sip/media_pipeline.go` for SIP to room, `pkg/sip/room.go` for room to SIP), using `jitterMaxLatency = 60 * time.Millisecond // should match mixer's target buffer size` in `media-sdk/rtp/jitter.go`. The depth is a compile-time constant; the only configuration is on or off (and the probability). Separately, the room-to-SIP mixer buffers independently of the jitter buffer: `DefaultInputBufferFrames = 5` frames of `DefFrameDur = 20 * time.Millisecond`, playback starting at `DefaultInputBufferMin = DefaultInputBufferFrames/2 + 1` frames (3 frames, 60 ms). LiveKit's documentation does not describe this behaviour. A docs search for `enable_jitter_buffer` found no page.

**Sources (2026-11-08).** https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/config/config.go · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/inbound.go · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/media_pipeline.go · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/room.go · https://raw.githubusercontent.com/livekit/media-sdk/078f077b642f/rtp/jitter.go · https://raw.githubusercontent.com/livekit/media-sdk/078f077b642f/jitter/buffer.go · https://raw.githubusercontent.com/livekit/media-sdk/078f077b642f/mixer/mixer.go · https://raw.githubusercontent.com/livekit/media-sdk/078f077b642f/media.go

**Verdict.** A jitter buffer exists and is partially configurable (on/off only): `CONFIRMED` in source, undocumented. Doc 02:21's framing as "RTP Egress Jitter Buffer ... Direct RTP packetization" with 35 ms and 50 ms: `UNVERIFIABLE` from documentation. No vendor publishes this stage, and the mixer's 60 to 100 ms design buffer alone is larger than the budget row, so E-03 and E-08 must measure it.

**Impact on the specs.** The egress row's mechanism description is wrong, and its numbers are hypotheses (standing rule 8).

**Proposed ruling (Chief Architect).** Doc 02:21 is renamed "Room-to-SIP bridge path (Opus decode, mixer, G.711 encode, RTP)" and its numbers stay provisional until E-08 reports measured P50 and P95. Whether to enable the jitter buffer is decided by E-08 under simulated network jitter, not assumed.

---

## Q3. Does `CLEAR_BUFFER` exist? What can actually be flushed?

**Claim or question.** Doc 02:106 ("Send `CLEAR_BUFFER` signal to LiveKit SIP egress (flushes queued RTP packets in <15 ms)"); Doc 13:80 (flushes RTP buffers in under 15 ms).

**What the official source says.**

`CLEAR_BUFFER` does not appear in the LiveKit documentation or source that was read. The SIP bridge registers exactly two RPC methods, `lk.sip.GetRemoteHeaders` and `lk.sip.EndCall` (`pkg/sip/rpc.go`). `pkg/sip/room.go` has no clear, flush or reset on outbound audio. `RoomService` (`livekit_room.proto`) has CreateRoom, ListRooms, DeleteRoom, ListParticipants, GetParticipant, RemoveParticipant, MutePublishedTrack, UpdateParticipant, UpdateSubscriptions, SendData, UpdateRoomMetadata, ForwardParticipant, MoveParticipant and PerformRpc; none flushes audio.

What does exist:

- `AudioSource` in the Python SDK (`rtc-v1.2.1`, `audio_source.py`): `queue_size_ms: int = 1000`; `clear_queue()` "Clears the internal audio queue, discarding all buffered audio data."; `wait_for_playout()`; `queued_duration` (wall-clock bookkeeping in Python: `max(self._q_size - time.monotonic() + self._last_capture, 0.0)`). Native side (`audio_track.cpp`): a 10 ms repeating task hands samples to WebRTC sinks; capacity is twice `queue_size_ms` (the source comment says "TODO: this is currently using x2 the queue size"); with `queue_size_ms=0` the frame goes straight to sinks and must be exactly 10 ms.
- Pipecat wires this: `LiveKitParams.audio_out_queue_size_ms: int = 1000`, and `LiveKitOutputTransport.process_frame` runs `self._client._audio_source.clear_queue()` on `InterruptionFrame`. Its own output queue is drained by `self._audio_queue.reset()` in `MediaSender.handle_interruptions`.
- LiveKit Agents, for comparison, creates `rtc.AudioSource(sample_rate, num_channels, queue_size_ms=200)` and clears the queue on interruption. This is the only reference point for a smaller queue that I found; it is not a recommendation for our exact stack.

Where audio can be waiting on the way to the caller, in order:

| # | Where | Size or control | Can we flush it? | Source |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Pipecat TTS service audio contexts | Generated audio not yet pushed | Yes, on `InterruptionFrame` (interruption reset) | Pipecat Interruptions docs; `services/tts_service.py` |
| 2 | Pipecat `MediaSender._audio_queue` | Everything TTS produced ahead of real time; written in `audio_out_10ms_chunks` (default 4 = 40 ms) | Yes, `_audio_queue.reset()` | `transports/base_output.py` |
| 3 | LiveKit `AudioSource` queue (in-process, native) | `queue_size_ms` default 1000 ms in Pipecat (capacity 2x per source comment); drained 10 ms at a time | Yes, `AudioSource.clear_queue()` | `audio_source.py`, `audio_track.cpp`, Pipecat `transport.py` |
| 4 | WebRTC encoder and network to the SFU | Packets already encoded and sent | No API | None documented |
| 5 | LiveKit SFU | Forwarding loop reads from the publisher buffer and broadcasts (`buff.ReadExtended` then `BroadcastRTP` in `pkg/sfu/receiver_base.go`); no audio-specific playout delay visible in that file; the buffer package itself was not audited; no flush API (`MutePublishedTrack` is mute, not flush) | No | `livekit/livekit` v1.13.11 |
| 6 | SIP bridge room-to-SIP mixer | Per-input ring buffer: 5 frames x 20 ms = 100 ms capacity; starts or restarts playing at 3 frames (60 ms); oldest samples dropped on overflow; optional 60 ms jitter buffer if enabled | No public flush, method or RPC | `media-sdk/mixer/mixer.go`, `ring/buffer.go`, `pkg/sip/room.go`, `rpc.go` |
| 7 | G.711 RTP to the carrier, carrier network, SBC, handset jitter buffers | Not documented; controlled by carrier and handset | No; depth and behaviour `UNVERIFIABLE` from any public source | None; E-03 measures the part we can see at a local SIP user agent |

**Sources (2026-11-08).**
- https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/rpc.go
- https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/sip/room.go
- https://raw.githubusercontent.com/livekit/protocol/fe8d6829960c/protobufs/livekit_room.proto
- https://raw.githubusercontent.com/livekit/python-sdks/rtc-v1.2.1/livekit-rtc/livekit/rtc/audio_source.py
- https://raw.githubusercontent.com/livekit/rust-sdks/052f089166b6864bc5f7e92906f6a7897b9f546c/webrtc-sys/src/audio_track.cpp (read at `main`, commit as named)
- https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/transports/livekit/transport.py
- https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/transports/base_output.py
- https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/transports/base_transport.py
- https://raw.githubusercontent.com/livekit/agents/1e352e413a2441b2c9cedcfe8f72392b2365b802/livekit-agents/livekit/agents/voice/room_io/_output.py (read at `main`, commit as named)
- https://raw.githubusercontent.com/livekit/livekit/v1.13.11/pkg/sfu/receiver_base.go
- https://raw.githubusercontent.com/livekit/media-sdk/078f077b642f/mixer/mixer.go
- https://raw.githubusercontent.com/livekit/media-sdk/078f077b642f/ring/buffer.go

**Verdict.** `REFUTED`. No `CLEAR_BUFFER` signal exists toward LiveKit SIP. Items 1 to 3 can be flushed; items 4 to 7 cannot. The "under 15 ms" figure has no vendor basis and cannot cover the whole path, because the bridge mixer alone holds audio in the tens of milliseconds by design (constants above, not a measurement).

**Impact on the specs.** Doc 02:106 and Doc 13:80 name a signal that does not exist. The barge-in budget (Doc 02:92 onward) needs a post-flush tail term for items 4 to 7. Pipecat's default 1000 ms queue makes ducking far worse than flushing, since flushing clears that queue but ducking cannot change audio already in it.

**Proposed ruling (Chief Architect).** Replace Doc 02:106 with: "On true interruption the orchestrator raises `InterruptionFrame`, which clears the Pipecat output queue and calls `AudioSource.clear_queue()`. Audio already past `AudioSource` cannot be recalled; the post-flush tail is measured and budgeted (E-03)." Set `audio_out_queue_size_ms` to the smallest value that does not cause underruns in E-03 (values around 100 to 200 ms to be tested; 200 ms is what LiveKit Agents uses). The target of under 15 ms applies only to the local steps (signal and queue clear) and is measured under E-03.

---

## Q4. Do LiveKit or Pipecat expose RTP timestamps or playout position? How do we know which words were played?

**Claim or question.** Doc 02:108 (truncate assistant transcript to "the exact word marker that was actually played out to the caller (tracked via RTP timestamp counters)"). Standing rejection trigger: "The conversation memory keeps words the caller never heard."

**What the official source says.**
- LiveKit Python SDK `rtc-v1.2.1`: `AudioFrame` has no timestamp, RTP timestamp or playout field; `AudioFrameEvent` has only `frame: AudioFrame` (`audio_frame.py`, `audio_stream.py`).
- `Track.get_stats` and `Room.get_rtc_stats` return W3C WebRTC statistics for the agent's own connection (`track.py`; docs: "WebRTC transport stats"). The docs page does not mention an RTP timestamp or playout position, and does not cover the SIP leg.
- LiveKit SIP exposes no playout state to applications. Its registered RPCs are the two named in Q3; its internal stats are not published as a playout API.
- LiveKit Agents reports `playback_position` ("How much of the audio was played back"), but `_wait_for_playout` computes it as pushed duration minus discarded minus `queued_duration` when interrupted: bookkeeping, not a playback clock.
- Pipecat documents the method as follows: the transport releases `TTSTextFrame`s in step with playback, and "Text that never played never reaches the assistant context aggregator." The docs add that with word timestamps "the word timestamps allow you to accurately capture which words were spoken up to that point." In code, this is two different mechanisms:
  - TTS services with word timestamps: `pts = max(last_pts, now) + provider_offset` in `utils/context/word_timestamp_tracker.py`, where `now` is the clock at the first TTS audio chunk (`start_word_timestamps`). The clock queue releases words at `pts` (`transports/base_output.py`, `_clock_task_handler`). Nothing there models transport latency.
  - TTS services without word timestamps: a `TTSTextFrame` goes through `handle_sync_frame` into the same FIFO queue as audio, and is pushed after the audio before it has been handed to `write_audio_frame`.
  - In both cases "released" means handed to the transport. With the default `AudioSource` queue, handed-off audio can still be sitting in that local queue for up to about one second, and items 4 to 7 in Q3 come after that. Pipecat's docs do not state this limit.
- User report (not official, pointer only): Pipecat issue #4996 (open on 2026-11-08, created 2026-07-10) reports heard text being lost from context because `InterruptionFrame` overtakes queued `TTSTextFrame`s. The related issue #4466 was closed as completed on 2026-05-15. Whether #4996 still reproduces on v1.15.0 is not established.

**Sources (2026-11-08).**
- https://raw.githubusercontent.com/livekit/python-sdks/rtc-v1.2.1/livekit-rtc/livekit/rtc/audio_frame.py
- https://raw.githubusercontent.com/livekit/python-sdks/rtc-v1.2.1/livekit-rtc/livekit/rtc/audio_stream.py
- https://raw.githubusercontent.com/livekit/python-sdks/rtc-v1.2.1/livekit-rtc/livekit/rtc/track.py
- https://docs.livekit.io/robotics/media/performance/stats/
- https://raw.githubusercontent.com/livekit/agents/1e352e413a2441b2c9cedcfe8f72392b2365b802/livekit-agents/livekit/agents/voice/room_io/_output.py
- https://raw.githubusercontent.com/livekit/agents/1e352e413a2441b2c9cedcfe8f72392b2365b802/livekit-agents/livekit/agents/voice/io.py
- https://docs.pipecat.ai/pipecat/fundamentals/interruptions
- https://docs.pipecat.ai/pipecat/learn/text-to-speech
- https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/utils/context/word_timestamp_tracker.py
- https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/transports/base_output.py
- https://github.com/pipecat-ai/pipecat/issues/4996 and https://github.com/pipecat-ai/pipecat/issues/4466 (state read through the GitHub API)

**Verdict.** RTP timestamp counters or playout position exposed to the application: `REFUTED`. "Exact word actually played" is not available from either product; every vendor method is an estimate at the transport-handoff boundary.

**Impact on the specs.** Doc 02:108 cannot be implemented as written. The rejection trigger still applies and is the binding constraint.

**Proposed ruling (Chief Architect).** Replace Doc 02:108 with: "Truncate the assistant transcript to an estimated playback position: word timing where the TTS provides it, minus the audio still queued in `AudioSource` at the interruption, minus a measured downstream offset (E-04). Where the TTS provides no word timing, commit only clauses whose audio was fully released and treat the interrupted clause as unspoken." The estimate must err toward dropping words, so the rejection trigger is respected. Measured error is reported under E-04 with P50, P95 and sample size.

---

## Q5. Pipecat version, Python requirement, LiveKit transport status and official services

**Claim or question.** Docs 02, 12:3 (Pipecat voice workers on Python 3.12); which services are official.

**What the official source says.**
- Current release: `pipecat-ai` 1.15.0 (PyPI `info.version`; GitHub release `v1.15.0`, published 2026-10-29T05:50:54Z). `requires-python = ">=3.11"` (`pyproject.toml`).
- LiveKit transport ships at `src/pipecat/transports/livekit/transport.py`, installed with the `livekit` extra: `livekit>=1.0.13,<2`, `livekit-api>=1.0.5,<2`, `tenacity>=8.2.3,<10.0.0`, `pyjwt>=2.12.0,<3`. Recent changes: `on_active_speaker_changed` and a mixed-audio option in v1.13.0, and the `audio_out_queue_size_ms` parameter. The docs page describes it as "real-time audio communication for Pipecat pipelines over LiveKit's WebRTC infrastructure". SIP is mentioned only for DTMF ("SIP DTMF tone received (available when using LiveKit with SIP/PSTN calls)"). The transport reads participant `name` and `metadata` only, has no participant-kind or `attributes` handling, and has no dispatch logic (`pipecat/runner/livekit.py` only mints tokens). Attaching a worker to a SIP room is ours to build; a LiveKit `participant_joined` webhook is the documented server-side signal.
- Official services, all in-tree at v1.15.0:

| Item | Status | Module and class |
| :--- | :--- | :--- |
| Sarvam ASR | Yes | `services/sarvam/stt.py`: `SarvamRealtimeSTTService` (`saaras:v3-realtime` default, `saaras:v4`; 8 and 16 kHz; interim transcripts) and `SarvamSTTService` |
| Sarvam TTS | Yes | `services/sarvam/tts.py`: `SarvamTTSService` (WebSocket), `SarvamHttpTTSService`; models `bulbul:v3` default, `bulbul:v4-flash`, `bulbul:v3-beta`, `bulbul:v2` deprecated |
| Cartesia TTS | Yes | `services/cartesia/tts.py`: `CartesiaTTSService`, `CartesiaHttpTTSService` |
| Vertex Gemini LLM | Yes | `services/google/vertex/llm.py`: `GoogleVertexLLMService`, with `location: str = "global"` by default |
| Silero VAD | Yes | `audio/vad/silero.py`: `SileroVADAnalyzer`; 8 and 16 kHz only; defaults `VAD_START_SECS = 0.2`, `VAD_STOP_SECS = 0.2`, `VAD_CONFIDENCE = 0.7`, `VAD_MIN_VOLUME = 0.6` |
| Krisp filter | Yes (under a new name) | `audio/filters/krisp_viva_filter.py`: `KrispVivaFilter`. Also `audio/turn/krisp_viva_turn.py`, `audio/vad/krisp_viva_vad.py`, `turns/user_start/krisp_viva_ip_user_turn_start_strategy.py`. Requires Krisp's own SDK (`import krisp_audio`), which is not a PyPI extra |

**Sources (2026-11-08).** https://pypi.org/pypi/pipecat-ai/json · https://api.github.com/repos/pipecat-ai/pipecat/releases/latest · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/pyproject.toml · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/CHANGELOG.md · https://docs.pipecat.ai/server/services/transport/livekit · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/transports/livekit/transport.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/runner/livekit.py · the module files named in the table at tag `v1.15.0` · https://docs.livekit.io/home/server/webhooks/

**Verdict.** `CONFIRMED` that all listed services are official at v1.15.0 and that the LiveKit transport is shipped and maintained. The Doc's implied "Krisp filter" name changed: `CHANGED` to `KrispVivaFilter`. Whether a Vertex region works for a given Gemini model belongs to P0-V1.

**Impact on the specs.** Doc 12:3's Python 3.12 is compatible. Worker attachment to SIP rooms (Doc 02:43 "attaches co-located ... Worker") is unbuilt work. `GoogleVertexLLMService` defaults to `global`, which would violate FR-02 if left unset.

**Proposed ruling (Chief Architect).** Pin `pipecat-ai==1.15.0` for Phase 0; extra `livekit` plus `sarvam`, `cartesia`, `silero`, `google`. Role 06 builds the room-attach step (webhook-driven, or an external dispatcher) and sets `location` explicitly to `asia-south1` in the LLM adapter, enforced by a test (FR-02).

---

## Q6. How interruptions work in Pipecat; word timestamps; does Sarvam provide them?

**Claim or question.** Doc 02:105-108; which TTS services provide word timestamps; does Sarvam.

**What the official source says.**

*Frames.* `InterruptionFrame` (a `SystemFrame`) is the interruption frame in `frames/frames.py` at v1.15.0: "Frame pushed to interrupt the pipeline." The older names `StartInterruptionFrame`, `StopInterruptionFrame` and `BotInterruptionFrame` do not appear in that file. Interruptions start when a user turn start strategy fires. The defaults are `[VADUserTurnStartStrategy, TranscriptionUserTurnStartStrategy]` (`turns/user_turn_strategies.py`). Per the docs, the user aggregator broadcasts the frame upstream and downstream, and it overtakes queued data frames because it is a system frame.

*Clearing output.* Docs: the TTS service resets, and the transport drains its queue of generated but unplayed audio. Source: `MediaSender.handle_interruptions` runs `self._audio_queue.reset()`, the LiveKit transport additionally runs `clear_queue()` (Q3).

*Context truncation.* Docs: "Text that never played never reaches the assistant context aggregator"; on interruption, the aggregator commits the spoken-so-far text. Source: `LLMAssistantAggregator._handle_interruptions` runs `await self._trigger_assistant_turn_stopped(interrupted=True)` then `await self.reset()`; the former calls `push_aggregation()`, which adds `{"role": "assistant", "content": aggregation}` to the context.

*Word timestamps.* Docs: "Services like Cartesia, ElevenLabs, and Rime provide word-level timestamps." Source: word frames get `pts` and are released on the clock (Q4); services without timestamps emit one `TTSTextFrame` per synthesized chunk after synthesis (`_push_spoken_text`, "the original (non-transformed) text after the TTS generation has completed"). So granularity without word timestamps is one LLM text chunk (a clause, under Doc 02 §3.2), not a word.

*Which services provide word timestamps (file-level check for a call to `add_word_timestamps`, tag `v1.15.0`):*

- Yes: Cartesia, ElevenLabs (standard and dialogue), Rime, Inworld, Hume, Azure, Speechify, Gradium, Soniox, Smallest, xAI, AssemblyAI, ResembleAI.
- No: **Sarvam** (`SarvamTTSService`, `SarvamHttpTTSService`), Deepgram (standard and Flux), AWS, Google TTS, OpenAI, Fish, Neuphonic, MiniMax, AsyncAI, Speechmatics, Together, Mistral, Groq, Camb, Bland, NVIDIA, Kokoro, Piper, Pocket TTS, XTTS.
- Not checked: SageMaker variants (`deepgram/sagemaker`, `deepgram/flux/sagemaker`, `nvidia/sagemaker`), and `rime/tts_v1.py`. Inherited base-class behaviour was not followed beyond the files named.

*Sarvam's own API:* the WebSocket reference (`/api-reference/text-to-speech/stream`) documents audio messages (`content_type`, `audio`, optional `request_id`), event notifications (`event_type: final`, an ISO 8601 `timestamp`) and errors. No word-level or chunk-level timing field is documented.

*Backchannel handling:* Pipecat's `MinWordsUserTurnStartStrategy(min_words=N)` applies N words while the bot speaks. Docs: "Require a minimum number of words so short utterances like "okay" or "yeah" don't interrupt the bot." The Krisp Interruption Prediction strategy is English-only (Q8), so Doc 02:104-105's negation tokens (`ruko`, `kadhu`, `nahi`) need custom logic.

**Sources (2026-11-08).** https://docs.pipecat.ai/pipecat/fundamentals/interruptions · https://docs.pipecat.ai/pipecat/learn/text-to-speech · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/frames/frames.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/processors/aggregators/llm_response_universal.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/services/tts_service.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/services/sarvam/tts.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/services/cartesia/tts.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/turns/user_start/min_words_user_turn_start_strategy.py · the per-service `tts.py` files named above, tag `v1.15.0` · https://docs.sarvam.ai/api-reference/text-to-speech/stream · https://github.com/pipecat-ai/pipecat/issues/4996

**Verdict.** Interruption frames, audio clearing and context truncation: `CONFIRMED` as documented in both docs and source. Word timestamps drive truncation: `CONFIRMED` for services that provide them, with the handoff caveat in Q4. Sarvam provides word timestamps: `REFUTED` for Pipecat's Sarvam service and for the documented Sarvam WebSocket API.

**Impact on the specs.** Doc 02:108's word-level truncation is not available on our default voice. With Sarvam, the transcript is at best clause-level, and the assistant context drops the entire clause being spoken unless we add word estimation. Cartesia has word timestamps but is limited by FR-08's scope.

**Proposed ruling (Chief Architect).** Default path: clause-level truncation with the "err toward dropping" rule from Q4. Word-level estimation for Sarvam (for example, phoneme-rate estimation or forced alignment of our own TTS audio) is optional future work only if E-04 shows clause-level truncation causes real repetition problems. Doc 02:104-105 is implemented as a custom user-turn-start strategy using interim transcripts from `SarvamRealtimeSTTService`, composing minimum-words logic with the negation-token list.

---

## Q7. Can Pipecat duck output audio without cancelling?

**Claim or question.** Doc 02:101 ("Immediately duck (attenuate) outbound AI audio volume by -12 dB").

**What the official source says.**
- `VolumeFrame` and `VolumeGainFrame` exist since v1.13.0 (`frames/frames.py`; docs: "The frame takes effect in order with the audio before it, and an interruption doesn't drop it."). `MediaSender._handle_frame` updates `_volume`/`_volume_gain` when the frame is dequeued from `_audio_queue`, with the code comment "updated in order with the audio". The gain is applied per chunk at dequeue, in `_apply_volume`. `audio_out_volume` defaults to 1.0 ("Volume of the output audio, as a multiplier on its samples, applied after the filter and before the mixer.").
- `SoundfileMixer` volume scales only the background file (`sound_np * self._volume`), not bot speech.
- `BaseAudioMixer` is an official extension point. `mix()` receives "the audio that is about to be sent from the output transport" (the with-mixer path calls it per dequeued chunk), and `MixerControlFrame`s are handled when they arrive at the transport, not queued behind the audio: `handle_mixer_control_frame` calls `self._mixer.process_frame(frame)` directly. There is no ducking implementation shipped.

Because audio that has already been queued in `_audio_queue` and in `AudioSource` (default 1000 ms) plays before any later in-order volume frame, `VolumeGainFrame` cannot duck audio already queued.

**Sources (2026-11-08).** https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/frames/frames.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/transports/base_output.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/transports/base_transport.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/audio/mixers/base_audio_mixer.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/audio/mixers/soundfile_mixer.py · https://docs.pipecat.ai/api-reference/server/frames/control-frames · https://docs.pipecat.ai/api-reference/server/services/transport/transport-params · https://github.com/pipecat-ai/pipecat/releases/tag/v1.13.0

**Verdict.** Built-in immediate ducking: `REFUTED`. Volume frames exist but are in-order. Ducking needs a custom gain stage.

**Impact on the specs.** Doc 02:101's under-120 ms duck requires three changes the spec does not list: (1) a custom gain stage at the output write boundary; (2) a much smaller `AudioSource` queue, since anything already queued can only be flushed, not ducked; (3) a shorter VAD start window, since Pipecat's default `start_secs` of 0.2 s would by itself spend 200 ms of the 120 ms budget.

**Proposed ruling (Chief Architect).** Implement ducking as a `BaseAudioMixer` subclass applying a smoothed gain in `mix()`, driven by an out-of-band `MixerUpdateSettingsFrame` issued by the barge-in state machine on VAD onset, with a `LiveKitOutputTransport` subclass as the fallback design. Lower `audio_out_queue_size_ms` and VAD `start_secs` as far as E-05 allows, and report the measured duck time.

---

## Q8. Does "Krisp VIVA" exist? 8 kHz models, licensing, privacy and call-home

**Claim or question.** Docs 02:17, 02:50, 12:69 ("KRISP_VIVA_SDK_LICENSE_KEY"); FR-10 (Krisp behind a mock in Phase 0).

**What the official source says.**
- **Name.** "Krisp VIVA SDK" is the product name, with models: Voice Isolation, Turn Prediction, Interruption Prediction, VAD. Pipecat integration: `KrispVivaFilter`, `KrispVivaTurn`, `KrispVivaVadAnalyzer`.
- **8 kHz models.** Krisp's Voice Isolation page lists telephony models `krisp-viva-vi-tel-v2.5.1` ("Best noise cancellation for 8–16 kHz audio"), `krisp-viva-vi-tel-lite-v2.5` ("Lowest CPU usage") and `krisp-viva-vi-tel-v2.7` ("The most ASR-friendly model"), and its model line-up table assigns 8 kHz audio to the telephony models only. Voice Isolation "adds about 20 ms of latency" (vendor figure). Pipecat supports sample rates 8000, 16000, 24000, 32000, 44100, 48000 (`krisp_instance.py`).
- **Licensing.** "Krisp SDK is a commercial product." "Developers will need to obtain a commercial license from Krisp Technologies, Inc to integrate the SDK into their products." Access is by request through the developer portal with a scoping call. The pricing page offers an "Early stage" tier and an Enterprise tier with "Volume pricing" and "Custom SLAs", with no figures; no SDK price is published.
- **Audio location.** "The VIVA SDK runs on your own servers, on CPU. Audio never leaves your machine." Security page: Krisp "does not access, collect, or store any audio data." Terms §7.2(a): "Krisp SDKs process Customer Content locally within Customer's own environment or Customer Products." and "Krisp does not receive, access, store or process Customer Content processed by a Krisp SDK." The hosted Voice Isolation API is different: its audio "is processed in Krisp's cloud."
- **Call home.** Terms (Last Updated: October 16, 2026), Exhibit A.2: "The Krisp SDK is designed to remain continuously connected to Krisp's servers for license verification, feature enablement and usage reporting." "If a connection cannot be established or maintained, the noise cancellation and other core features" are affected and "will be automatically disabled until reconnection is achieved." Customer must ensure "network connectivity between each deployed instance of the Krisp SDK and Krisp's designated servers". Usage Data is "minutes processed, SDK version and server or device counts, license verification data, telemetry" and "does not include the content of any Customer Content". Krisp "may specify in the Documentation a grace period or offline tolerance". The Security page says the SDK "accesses the network only for license verification needs", which is narrower than the Terms. The quickstart describes two builds: the usage-reporting build `krisp-viva-uar-python-sdk` "needs your API key", and the standard `krisp-viva-python-sdk` "takes no key". Pipecat says `KRISP_VIVA_API_KEY` is "required for Krisp SDK v1.6.1 and later." I found no statement of where Krisp's servers are located.
- **LiveKit's Krisp feature is not available to us.** LiveKit SIP's `krisp_enabled` is a no-op in open source (`GetMediaProcessor` in `pkg/service/service.go` "always returns `nil`", *source only*); LiveKit's self-hosting comparison lists noise cancellation at the SIP trunk as "N/A" for self-hosted.

**Sources (2026-11-08).** https://krisp.ai/developers/ · https://krisp.ai/developers/voice-isolation/ · https://krisp.ai/pricing/ · https://krisp.ai/api-terms-of-service/ · https://krisp.ai/blog/viva-2-0-ai-infrastructure-for-voice-ai-agents/ · https://developers-docs.krisp.ai/docs/voice-isolation · https://developers-docs.krisp.ai/docs/getting-started-server · https://developers-docs.krisp.ai/docs/quickstart-viva-sdk · https://developers-docs.krisp.ai/docs/licensing-information · https://developers-docs.krisp.ai/docs/privacy · https://docs.pipecat.ai/server/utilities/audio/krisp-viva-filter · https://docs.pipecat.ai/pipecat/features/krisp-viva · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/audio/krisp_instance.py · https://raw.githubusercontent.com/livekit/sip/v1.23.0/pkg/service/service.go · https://docs.livekit.io/transport/self-hosting/

**Verdict.**
- "Krisp VIVA" exists: `CONFIRMED`.
- 8 kHz models: `CONFIRMED` (telephony line-up).
- Audio stays on our servers: `CONFIRMED` (SDK); the Voice Isolation API is separate and must not be used under FR-02.
- SDK calls home: `CONFIRMED` per the Terms; the exact behaviour per build, and any offline or grace tolerance, `UNVERIFIABLE` without Krisp's contract documentation.
- Price: `UNVERIFIABLE` (no public SDK price; would require a sales contact, which the brief forbids).
- Location of Krisp's licence servers: `UNVERIFIABLE` (not stated).

**Impact on the specs.** The Terms' connectivity requirement conflicts with the literal test in Doc 13:106 ("zero outbound connections outside Indian regions"). Doc 12:69's variable `KRISP_VIVA_SDK_LICENSE_KEY` does not match what Pipecat reads (`KRISP_VIVA_API_KEY`). Since Krisp is behind a mock in Phase 0 (FR-10), nothing here blocks Phase 0, but it blocks moving Krisp out of the mock.

**Proposed ruling (Founder, because it touches Doc 06 / FR-02 boundaries and a commercial contract).** Before Krisp leaves the mock, (1) confirm with Krisp in the contract which build is used, what is transmitted, where the servers are, and whether an India endpoint exists; (2) record a Founder ruling on whether license and usage-data traffic (no audio, no transcripts) to Krisp's servers is an acceptable exception to the egress audit; (3) if no acceptable answer, evaluate open alternatives or run without Krisp and let E-11 decide. The Doc 12:69 variable is renamed, or the adapter maps it to `KRISP_VIVA_API_KEY` (Chief Architect, low impact).

---

## Q9. Smart Turn: version, licence, inference time, sample rates, VAD interaction, and the 140 ms budget

**Claim or question.** Doc 02:17 ("Krisp VIVA 8kHz + SmartTurn v2", P50 140 ms, P95 200 ms) and Doc 02:53.

**What the official source says.**
- **Version.** Pipecat ships `smart-turn-v3.2-cpu.onnx` and `LocalSmartTurnAnalyzerV3` ("set, the bundled smart-turn-v3.2-cpu model will be used"). The repository README is titled "Smart Turn v3.2". `LocalSmartTurnAnalyzerV2` is deprecated: "deprecated since 0.0.106 and will be removed in 2.0.0." Since v0.0.102, `TurnAnalyzerUserTurnStopStrategy` with `LocalSmartTurnAnalyzerV3` is Pipecat's default stop strategy.
- **Licence.** "This is a truly open model (BSD 2-clause license)." The model card lists `License: bsd-2-clause`.
- **Published CPU inference.** README: "Runs in as little as 10ms on some CPUs, and under 100ms on most cloud instances", and "inference completing in around 65ms on a standard 1x instance when using `LocalSmartTurnAnalyzerV3`". Daily's v3 announcement (2025-09-11, for v3, not v3.2) gives a table: 12.6 ms on AWS c7a.2xlarge, 15.2 ms on c8g.2xlarge, 17.7 ms on Modal 6 cores, 33.8 ms on t3.2xlarge, 59.8 ms on c8g.medium, 94.8 ms on t3.medium. No figure is published for `c7i.2xlarge` (the Doc 08:37 instance type) or for 45 concurrent calls per node.
- **Sample rates.** "Smart Turn takes 16kHz mono PCM audio as input." Pipecat: `_MODEL_SAMPLE_RATE = 16000` and `soxr.resample(audio_array, actual_rate, _MODEL_SAMPLE_RATE, quality="HQ")` when the pipeline rate differs. Published accuracy at 8 kHz band-limited input: not found.
- **VAD interaction.** "The model is designed to be used in conjunction with a lightweight VAD model such as Silero." Docs: "Smart Turn Detection requires VAD to be enabled and works best when the VAD analyzer is set to a short `stop_secs` value." "We recommend 0.2 seconds, which is the default value." "When VAD detects a pause in speech, the Smart Turn model analyzes the audio from the most recent 8 seconds". `VADParams.stop_secs` default is 0.2 (`VAD_STOP_SECS = 0.2`). `TurnAnalyzerUserTurnStopStrategy` runs `analyze_end_of_turn()` on `VADUserStoppedSpeakingFrame`. The Smart Turn `stop_secs` (default 3 s) is a separate fallback timeout. Krisp's own Turn Prediction works the same way: "once VAD reports silence for about 200 ms, it scans the last few seconds of buffered audio".
- **Languages.** README list of 23: Arabic, Bengali, Chinese, Danish, Dutch, German, English, Finnish, French, Hindi, Indonesian, Italian, Japanese, Korean, Marathi, Norwegian, Polish, Portuguese, Russian, Spanish, Turkish, Ukrainian, Vietnamese. Telugu is not listed. Krisp's Getting Started page says "The `krisp-viva-tp-v3` model works with all languages", while its VIVA 2.0 post names 12-plus languages including Hindi and not Telugu. Krisp's Interruption Prediction v1 "is English-only at launch".

**Sources (2026-11-08).** https://raw.githubusercontent.com/pipecat-ai/smart-turn/4786657e242dfe77dd138699ac564ee074a2a543/README.md (read at `main`, commit as named) · https://huggingface.co/pipecat-ai/smart-turn-v3 · https://www.daily.co/blog/announcing-smart-turn-v3-with-cpu-inference-in-just-12ms/ · https://docs.pipecat.ai/api-reference/server/utilities/turn-detection/smart-turn-overview · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/audio/turn/smart_turn/local_smart_turn_v3.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/audio/turn/smart_turn/local_smart_turn_v2.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/audio/turn/smart_turn/base_smart_turn.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/audio/vad/vad_analyzer.py · https://raw.githubusercontent.com/pipecat-ai/pipecat/v1.15.0/src/pipecat/turns/user_stop/turn_analyzer_user_turn_stop_strategy.py · https://developers-docs.krisp.ai/docs/getting-started-server · https://krisp.ai/blog/viva-2-0-ai-infrastructure-for-voice-ai-agents/

**Verdict.**
- "SmartTurn v2": `CHANGED`. Current model is Smart Turn v3.2; v2 is deprecated in Pipecat.
- BSD 2-clause licence, 16 kHz input, VAD-gated inference: `CONFIRMED`.
- 140 ms P50 (Doc 02:17): `REFUTED` on published figures. The stage must include the VAD silence window (200 ms recommended) before inference even starts, plus published inference of about 10 to 100 ms, plus Krisp's published 20 ms. Published figures alone sum to at least about 230 ms (200 + 10 + 20). Reaching 140 ms would require a VAD window of roughly 100 ms or less even at the fastest published inference, which is not a vendor-recommended setting and whose accuracy cost is unpublished. This is arithmetic on published figures, not a measurement.
- Telugu: `UNVERIFIABLE`. The model card's language list excludes it; behaviour on Telugu speech has no published data. Krisp's Turn Prediction language claim conflicts between its own docs and blog.

**Impact on the specs.** Doc 02:17 names an outdated model and a budget that published figures do not support. Because Telugu is a launch language (FR-12), the turn model choice affects the first customers. The overall P50 target of 655 ms is not changed by this entry; the stage budget must be re-balanced from measured data, under Role 06's measurement rule.

**Proposed ruling (Chief Architect).** Doc 02:17 becomes "Krisp VIVA (telephony, 8 kHz) behind a mock until cleared + `LocalSmartTurnAnalyzerV3` (Smart Turn v3.2)", with the 140/200 ms row marked provisional until E-06 reports measured P50 and P95 with sample size. For te-IN specifically, Smart Turn and any Krisp turn model must pass an accuracy check on synthetic Telugu at 8 kHz band-limited input in E-06 before being relied on.

---

## Rulings proposed in this file

| Document and line | Problem | Proposed ruling | Approval needed |
| :--- | :--- | :--- | :--- |
| Docs 02:42, 04:47-54 | Diversion extraction and tenant lookup placed in LiveKit | Lookup happens in the worker; `include_headers: SIP_ALL_HEADERS`; `lk.sip.GetRemoteHeaders` first, `sip.h.*` fallback; Priority 4 fallback unchanged | Chief Architect |
| Doc 02:16, 02:45, 02:68 | G.711 passthrough and raw 8 kHz path | No passthrough; bridge transcodes to Opus 48 kHz; worker uses decoded PCM; measure in E-08 | Chief Architect |
| Doc 02:21 | "RTP Egress Jitter Buffer" row | Rename to "Room-to-SIP bridge path"; numbers provisional until measured | Chief Architect |
| Docs 02:106, 13:80 | `CLEAR_BUFFER` does not exist | Replace with `InterruptionFrame` + `AudioSource.clear_queue()`; tail measured in E-03; under-15 ms only covers local steps | Chief Architect |
| Doc 02:108 | Exact word via RTP counters is impossible | Estimated position, biased to dropping words; clause-level on Sarvam; error measured in E-04 | Chief Architect |
| Doc 02:101 | Ducking is not built in | Custom gain stage with out-of-band control; smaller queue; shorter VAD start window | Chief Architect |
| Doc 02:17 | "SmartTurn v2"; 140/200 ms unsupported | Smart Turn v3.2 and `LocalSmartTurnAnalyzerV3`; provisional budget until E-06 | Chief Architect |
| Docs 01:80, 09:82 | mTLS unavailable on LiveKit SIP | TLS + SRTP + IP allowlist for BYOT, or a separate design with a front proxy | Chief Architect (Founder if a contractual promise) |
| Docs 08:29, 13:92 | 302 unavailable | Carrier failover for edge outages; REFER or bridge for mid-call failure | Chief Architect with Roles 07 and 08 |
| Doc 12:69 | Env variable name mismatch | Rename or map to `KRISP_VIVA_API_KEY` | Chief Architect |
| Doc 13:106 and Krisp Terms Exhibit A | SDK must stay connected to Krisp's servers | Founder ruling before Krisp leaves the mock | Founder |
| FR-02 and Pipecat default `location="global"` | Default Vertex location is global | Adapter sets `asia-south1` explicitly, enforced by test | Chief Architect |

---

## Experiments that must be run locally

All of these use local Docker with `mem_limit` (FR-14), one heavy step at a time, a local SIP user agent such as SIPp or pjsua (no real calls), and synthetic audio only. Every timing result is reported as P50 and P95 with sample size, or marked "could not be measured". Paid vendor use stays within FR-11.

**E-01. SIP header exposure.** Local LiveKit server and SIP service; send INVITEs with `Diversion` and `History-Info`, including one header line, several lines, and comma-separated values. Test `include_headers: SIP_ALL_HEADERS`, an explicit `headers_to_attributes` map with non-X names, and `lk.sip.GetRemoteHeaders`. Settles the documented X-only restriction and first-versus-last behaviour. Setup note: Docker Desktop host networking must be enabled, or use a narrowed `rtp_port` range with published ports.

**E-02. Pre-answer routing.** Hold publishing until the tenant lookup finishes; confirm the caller stays at 180 Ringing and the 200 OK follows the track subscription; measure join and read timing; confirm `lk.sip.EndCall` during ringing returns 486; test a short `ringing_timeout` and `ringing_timeout_status`.

**E-03. Flush tail.** Publish known audio, trigger `InterruptionFrame`, and capture RTP at the local SIP user agent. Measure time from interruption to last audible RTP for `audio_out_queue_size_ms` of 1000, 200, 100, 50 and the `queue_size_ms=0` fast path with 10 ms chunks. Also record underruns. Decides the queue setting.

**E-04. Word truncation accuracy.** With a word-timestamp TTS (Cartesia, synthetic text, FR-08) and Sarvam, compare the committed assistant text with the words actually present in captured RTP (forced alignment). Measure overshoot and undershoot in words and milliseconds; confirm the bias never keeps unheard words; check whether Pipecat issue #4996 reproduces on v1.15.0.

**E-05. Ducking latency.** Implement the custom gain stage; measure time from VAD onset to -12 dB in captured RTP, restore time, and audible artifacts, across queue sizes and VAD `start_secs` values.

**E-06. Turn detection stage.** Measure end-of-speech to turn-complete for Silero plus Smart Turn v3.2 at VAD `stop_secs` 0.2, 0.15 and 0.1 s, with 8 kHz band-limited synthetic speech in te-IN, hi-IN and en-IN. Report inference time and classification accuracy per language. Note the difference between this machine and the target `c7i.2xlarge`.

**E-07. SIP security and codecs.** TLS listener with a test certificate; check that no client certificate is requested (TLS handshake inspection); SRTP with SDES and `SIP_MEDIA_ENCRYPT_REQUIRE`; INVITEs offering PCMA only, PCMU only, and G.722 with G.711, confirming the selected codec.

**E-08. Media path and jitter.** Confirm sample rates and frame sizes reaching Pipecat (Opus 48 kHz to pipeline rate); measure added bridge latency and CPU; compare `enable_jitter_buffer` off and on under simulated jitter and loss.

**E-09. Worker attachment.** Measure the time from INVITE to worker joined for the webhook-driven spawn path, and confirm one worker per room.

**E-10. Transfer.** `TransferSIPParticipant` (REFER) against a local SIP user agent; bridge via `CreateSIPParticipant`. Carrier behaviour with Plivo remains for Sprint 2 (P0-V4).

**E-11. Krisp (only after Founder approval; FR-10 keeps it mocked in Phase 0).** Measure 8 kHz filter latency and CPU; capture network egress from the SDK to record which hosts it contacts and what happens if they are unreachable.
