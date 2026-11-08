# P0-B4: Provider interfaces, mock adapters and the production gate

**Owner:** Role 08 (Senior SRE)
**Read:** Docs 12 and 13 (rule 3); `engineering/spec-corrections.md` (FR-09, FR-10, FR-13, SC-117); `packages/shared-schemas/`
**May change:** `packages/shared-schemas/python/arohha_contracts/providers.py` and `provider_gate.py` (additions only, listed in your report for Chief Architect review), `apps/voice-orchestrator/mocks/`, `apps/api-gateway/mocks/`, `apps/*/tests/`, `scripts/`, `infra/docker/` (production Dockerfiles only)
**Depends on:** P0-B1, P0-B2

## Goal

Every external vendor sits behind a typed interface. Every local stand-in is tagged `MOCK_PROVIDER_NOT_FOR_PROD`. A test proves production builds refuse them.

## Requirements

**Interfaces** (Python `Protocol` classes, one per port, shaped from the real vendor APIs in `engineering/vendor-check/`): LLM streaming, streaming ASR, streaming TTS, noise suppression and turn detection, SIP and telephony control, WhatsApp, payments, DLT and DND lookup, object storage, key management.

**Mocks.** Voice-path mocks in `apps/voice-orchestrator/mocks/`. Control-plane mocks in `apps/api-gateway/mocks/`. Each one is a complete behavioural stand-in. It honours the interface, can simulate delays and failures for chaos testing, and has `MOCK_PROVIDER_NOT_FOR_PROD` in its class attributes and module docstring.
- The **WhatsApp mock** persists outbound and inbound cards to the `whatsapp_messages` table and exposes them for the UI inspector. It makes no network calls at all (FR-09).
- The mocks are stand-ins only for vendors without live credentials. Vertex AI, Sarvam, Cartesia and Plivo each get a mock too, so tests run offline, but their real adapters come in Sprint 1 and 2.

**Gate** (`provider_gate.py`). `get_provider(port)` returns the adapter chosen by settings.
- If `APP_ENV=production`, a mock is refused regardless of `ALLOW_MOCK_PROVIDERS` (SC-117).
- If `ALLOW_MOCK_PROVIDERS` is anything other than the string `true`, a mock is refused.
- Refusal raises an error that stops the process at start-up, never a silent fallback.
- Both apps resolve every port at start-up, so a misconfiguration fails immediately rather than on the first call.

**Production images.** Multi-stage Dockerfiles for `api-gateway` and `voice-orchestrator` whose production target does not contain any `mocks/` directory.

**CI gate.** Fill the mock-gate step in `scripts/ci_local.py`: it fails if a production env file enables mocks, if a production image contains a mock file, or if any class tagged `MOCK_PROVIDER_NOT_FOR_PROD` is importable from production code paths. The step also prints the full list of mocks in place, for the Red-Team and the founder package.

## Acceptance tests (paste real output)

1. With `APP_ENV=production` and `ALLOW_MOCK_PROVIDERS=true`, each app exits non-zero at start-up, naming the mock it refused. Run the real entry points, not just a unit test.
2. With `APP_ENV=development` and `ALLOW_MOCK_PROVIDERS=false`, a mock is refused.
3. With the development defaults, both apps start on mocks.
4. Build the production image of each service one at a time. A test inspects the image and proves no `mocks/` directory exists and importing a mock fails.
5. A test enumerates every mock class and asserts it carries the tag and is refused by the gate. A new untagged mock fails the test.
6. WhatsApp mock: sending a card writes a row in `whatsapp_messages`. A test proves no outbound socket is opened.
7. `python scripts/ci_local.py` passes with the gate step active. Temporarily enabling mocks in a production env file makes it fail (show it, then restore).

Commit in small commits with clear messages and no AI attribution.
