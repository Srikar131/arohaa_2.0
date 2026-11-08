# ADR-009: Provider interfaces and the mock gate

**Status:** Accepted (Chief Architect).

**Decision.** Every vendor sits behind a typed interface. Every local stand-in carries `MOCK_PROVIDER_NOT_FOR_PROD`. `get_provider` refuses mocks when `APP_ENV=production`, whatever `ALLOW_MOCK_PROVIDERS` says, and refuses them whenever `ALLOW_MOCK_PROVIDERS` is not exactly `true` (SC-117). Both apps resolve every provider at start-up, so a wrong setting stops the process immediately. Production images contain no `mocks/` directory. CI proves all of this and prints the list of mocks in place.

**Rejected.** A single `ALLOW_MOCK_PROVIDERS` flag with no image-level control: one bad environment variable would run mocks in production. Silent fallback to a mock when a vendor fails: it would hide outages and fake success.

**Consequences.** Nothing using a mock can be called production-ready. The founder can always see which mocks remain.
