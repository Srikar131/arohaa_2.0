"""Choosing provider adapters and refusing mocks where they do not belong (ADR-009, SC-117).

``get_provider(port)`` returns the adapter chosen by the process environment: the variable
``PROVIDER_<PORT>`` names an adapter in the catalog below, and when it is unset the port's default
is the local stand-in for that vendor.

Mocks are refused here, always before their code is imported:

* ``APP_ENV=production`` refuses a mock whatever ``ALLOW_MOCK_PROVIDERS`` says (SC-117).
* Anything other than the exact string ``ALLOW_MOCK_PROVIDERS=true`` refuses a mock.

A refusal raises an error that stops the process. There is no fallback, silent or otherwise. Both
apps call ``resolve_app_providers_or_exit`` first thing at start-up, so a wrong setting fails
immediately rather than on the first call. The ports are resolved in full before anything else
runs, and a refusal names every mock it refused.

The catalog holds module paths as strings. Mock modules live only in ``apps/*/mocks/``, which do not
exist in production images, and this module never imports them unless the gate has allowed the mock.
Real adapters are catalog entries with ``is_mock=False``; the first three are the voice loop's.
"""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import ModuleType
from typing import Any, Final, Literal, cast, overload

from arohha_contracts.providers import (
    DltDndLookupProvider,
    KeyManagementProvider,
    LlmStreamingProvider,
    NoiseAndTurnProvider,
    ObjectStorageProvider,
    PaymentsProvider,
    ProviderPort,
    StreamingAsrProvider,
    StreamingTtsProvider,
    TelephonyControlProvider,
    WhatsappProvider,
)

MOCK_TAG: Final = "MOCK_PROVIDER_NOT_FOR_PROD"
APP_ENV_VARIABLE: Final = "APP_ENV"
ALLOW_MOCKS_VARIABLE: Final = "ALLOW_MOCK_PROVIDERS"
PROVIDER_VARIABLE_PREFIX: Final = "PROVIDER_"

PRODUCTION_APP_ENV: Final = "production"
ALLOW_MOCKS_VALUE: Final = "true"
DEFAULT_ADAPTER_NAME: Final = "mock"

API_GATEWAY_APP: Final = "api-gateway"
VOICE_ORCHESTRATOR_APP: Final = "voice-orchestrator"

AppName = Literal["api-gateway", "voice-orchestrator"]


@dataclass(frozen=True, slots=True)
class AdapterSpec:
    """One entry in the catalog: where an adapter lives and whether it is a mock."""

    port: ProviderPort
    name: str
    module: str
    class_name: str
    is_mock: bool
    app: AppName

    @property
    def qualified_name(self) -> str:
        return f"{self.module}:{self.class_name}"


def _mock(
    port: ProviderPort, name: str, module: str, class_name: str, app: AppName = API_GATEWAY_APP
) -> AdapterSpec:
    return AdapterSpec(port=port, name=name, module=module, class_name=class_name, is_mock=True, app=app)


def _real(
    port: ProviderPort, name: str, module: str, class_name: str, app: AppName = API_GATEWAY_APP
) -> AdapterSpec:
    return AdapterSpec(port=port, name=name, module=module, class_name=class_name, is_mock=False, app=app)


# Every adapter, real or mock, is listed here and nowhere else. A new adapter that is not listed
# cannot be selected, and tests fail if a tagged class exists under apps/*/mocks/ without an entry.
ADAPTER_CATALOG: Final[tuple[AdapterSpec, ...]] = (
    _mock(
        ProviderPort.LLM_STREAMING,
        DEFAULT_ADAPTER_NAME,
        "mocks.llm_streaming",
        "VertexGeminiLlmMock",
        VOICE_ORCHESTRATOR_APP,
    ),
    _mock(
        ProviderPort.STREAMING_ASR,
        DEFAULT_ADAPTER_NAME,
        "mocks.streaming_asr",
        "SarvamRealtimeAsrMock",
        VOICE_ORCHESTRATOR_APP,
    ),
    _mock(
        ProviderPort.STREAMING_TTS,
        DEFAULT_ADAPTER_NAME,
        "mocks.streaming_tts",
        "SarvamBulbulTtsMock",
        VOICE_ORCHESTRATOR_APP,
    ),
    # Cartesia is reachable only by naming this adapter explicitly (FR-08 scope notes).
    _mock(
        ProviderPort.STREAMING_TTS,
        "cartesia_mock",
        "mocks.streaming_tts",
        "CartesiaSonicTtsMock",
        VOICE_ORCHESTRATOR_APP,
    ),
    _mock(
        ProviderPort.NOISE_AND_TURN,
        DEFAULT_ADAPTER_NAME,
        "mocks.noise_and_turn",
        "KrispSmartTurnMock",
        VOICE_ORCHESTRATOR_APP,
    ),
    _mock(
        ProviderPort.TELEPHONY_CONTROL,
        DEFAULT_ADAPTER_NAME,
        "mocks.telephony_control",
        "LiveKitPlivoTelephonyMock",
        VOICE_ORCHESTRATOR_APP,
    ),
    # The real adapters of the voice loop (Milestone 1, row 3). Each is chosen by name:
    # PROVIDER_LLM_STREAMING=vertex, PROVIDER_STREAMING_ASR=sarvam, PROVIDER_STREAMING_TTS=sarvam.
    _real(
        ProviderPort.LLM_STREAMING,
        "vertex",
        "providers.vertex_gemini",
        "VertexGeminiLlm",
        VOICE_ORCHESTRATOR_APP,
    ),
    _real(
        ProviderPort.STREAMING_ASR,
        "sarvam",
        "providers.sarvam",
        "SarvamRealtimeAsr",
        VOICE_ORCHESTRATOR_APP,
    ),
    _real(
        ProviderPort.STREAMING_TTS,
        "sarvam",
        "providers.sarvam",
        "SarvamBulbulTts",
        VOICE_ORCHESTRATOR_APP,
    ),
    # More engines a Control Room call can choose by name (resolve_named_adapter). Sarvam's chat
    # model and its cloned voices are India-hosted. Cartesia is not: the founder allowed it for the
    # voice lab and for test calls from the Control Room only (FR-08, FR-46), and no PROVIDER_
    # setting on the server selects it.
    _real(
        ProviderPort.LLM_STREAMING,
        "sarvam_chat",
        "providers.sarvam_chat",
        "SarvamChatLlm",
        VOICE_ORCHESTRATOR_APP,
    ),
    _real(
        ProviderPort.STREAMING_TTS,
        "sarvam_clone",
        "providers.sarvam",
        "SarvamCloneTts",
        VOICE_ORCHESTRATOR_APP,
    ),
    _real(
        ProviderPort.STREAMING_TTS,
        "cartesia",
        "providers.cartesia",
        "CartesiaSonicTts",
        VOICE_ORCHESTRATOR_APP,
    ),
    _real(
        ProviderPort.STREAMING_TTS,
        "elevenlabs",
        "providers.elevenlabs",
        "ElevenLabsTts",
        VOICE_ORCHESTRATOR_APP,
    ),
    _mock(ProviderPort.WHATSAPP, DEFAULT_ADAPTER_NAME, "mocks.whatsapp", "LocalWhatsappMock"),
    _mock(ProviderPort.PAYMENTS, DEFAULT_ADAPTER_NAME, "mocks.payments", "RazorpayPaymentsMock"),
    _mock(ProviderPort.DLT_DND_LOOKUP, DEFAULT_ADAPTER_NAME, "mocks.dlt_dnd", "LocalDltDndLookupMock"),
    _mock(
        ProviderPort.OBJECT_STORAGE, DEFAULT_ADAPTER_NAME, "mocks.object_storage", "LocalObjectStorageMock"
    ),
    _mock(ProviderPort.KEY_MANAGEMENT, DEFAULT_ADAPTER_NAME, "mocks.key_management", "LocalKmsMock"),
    # Production India-resident control-plane adapters (API_GATEWAY_APP).
    _real(ProviderPort.WHATSAPP, "meta_cloud", "providers.whatsapp_cloud", "MetaWhatsappCloudProvider"),
    _real(ProviderPort.PAYMENTS, "razorpay", "providers.razorpay", "RazorpayPaymentsProvider"),
    _real(ProviderPort.DLT_DND_LOOKUP, "india_dlt", "providers.dlt_dnd", "IndiaDltDndLookupProvider"),
    _real(ProviderPort.OBJECT_STORAGE, "gcp_gcs", "providers.gcp_storage", "GcsObjectStorageProvider"),
    _real(ProviderPort.KEY_MANAGEMENT, "gcp_kms", "providers.gcp_kms", "GcpKmsProvider"),
)


class ProviderGateError(RuntimeError):
    """The process must not start with this configuration."""


class MockProviderRefusedError(ProviderGateError):
    """A mock was chosen where mocks are not allowed. Names the mock and the reason."""

    def __init__(self, spec: AdapterSpec, reason: str) -> None:
        super().__init__(
            f"port {spec.port.value}: refused mock adapter {spec.class_name} "
            f"({spec.qualified_name}, adapter name {spec.name!r}): {reason}"
        )
        self.spec = spec
        self.reason = reason


class UnknownAdapterError(ProviderGateError):
    """``PROVIDER_<PORT>`` names an adapter that is not in the catalog."""


class ProviderLoadError(ProviderGateError):
    """The selected adapter could not be imported or built. Never answered with a fallback."""


class UntaggedMockError(ProviderGateError):
    """A mock without the tag, or a real adapter entry that points at a tagged class."""


@dataclass(frozen=True, slots=True)
class GateEnvironment:
    """The raw settings the gate reads, kept raw because only the exact string ``true`` counts."""

    app_env: str | None
    allow_mock_providers: str | None
    values: Mapping[str, str]

    @classmethod
    def read(cls, environ: Mapping[str, str] | None = None) -> GateEnvironment:
        values = dict(os.environ) if environ is None else environ
        return cls(
            app_env=values.get(APP_ENV_VARIABLE),
            allow_mock_providers=values.get(ALLOW_MOCKS_VARIABLE),
            values=values,
        )


def provider_variable(port: ProviderPort) -> str:
    """The environment variable that selects an adapter for ``port``."""
    return f"{PROVIDER_VARIABLE_PREFIX}{port.value.upper()}"


def adapters_for_port(port: ProviderPort) -> tuple[AdapterSpec, ...]:
    return tuple(spec for spec in ADAPTER_CATALOG if spec.port is port)


def ports_for_app(app_name: AppName) -> tuple[ProviderPort, ...]:
    """The ports one app owns, in declaration order. Each port belongs to exactly one app."""
    owned = {spec.port for spec in ADAPTER_CATALOG if spec.app == app_name}
    if not owned:
        raise ProviderGateError(f"unknown app name {app_name!r}")
    return tuple(port for port in ProviderPort if port in owned)


def select_adapter(port: ProviderPort, gate: GateEnvironment) -> AdapterSpec:
    """The catalog entry named by ``PROVIDER_<PORT>``, or the port's default when it is unset."""
    variable = provider_variable(port)
    requested = gate.values.get(variable, "").strip() or DEFAULT_ADAPTER_NAME
    for spec in adapters_for_port(port):
        if spec.name == requested:
            return spec
    known = ", ".join(spec.name for spec in adapters_for_port(port)) or "(none)"
    raise UnknownAdapterError(
        f"port {port.value}: {variable}={requested!r} is not a known adapter; known adapters: {known}"
    )


def mock_refusal_reason(gate: GateEnvironment) -> str | None:
    """Why a mock cannot run under these settings, or ``None`` if it may."""
    if gate.app_env == PRODUCTION_APP_ENV:
        return (
            f"{APP_ENV_VARIABLE}={PRODUCTION_APP_ENV} refuses mock adapters "
            f"whatever {ALLOW_MOCKS_VARIABLE} says (SC-117)"
        )
    if gate.allow_mock_providers != ALLOW_MOCKS_VALUE:
        return (
            f"{ALLOW_MOCKS_VARIABLE} is {gate.allow_mock_providers!r}; only the exact "
            f"string {ALLOW_MOCKS_VALUE!r} allows a mock adapter (ADR-009)"
        )
    return None


def require_mock_allowed(spec: AdapterSpec, gate: GateEnvironment) -> None:
    """Raise ``MockProviderRefusedError`` if ``spec`` is a mock the settings do not allow."""
    if not spec.is_mock:
        return
    reason = mock_refusal_reason(gate)
    if reason is not None:
        raise MockProviderRefusedError(spec, reason)


def _load_adapter_class(spec: AdapterSpec) -> type[Any]:
    try:
        module: ModuleType = importlib.import_module(spec.module)
    except ImportError as error:
        raise ProviderLoadError(
            f"port {spec.port.value}: adapter {spec.qualified_name} cannot be imported "
            f"({type(error).__name__}: {error}). A production image never contains mocks."
        ) from error
    try:
        adapter_class: type[Any] = getattr(module, spec.class_name)
    except AttributeError as error:
        raise ProviderLoadError(
            f"port {spec.port.value}: module {spec.module} has no class {spec.class_name}"
        ) from error
    if spec.is_mock:
        if getattr(adapter_class, MOCK_TAG, False) is not True or MOCK_TAG not in (module.__doc__ or ""):
            raise UntaggedMockError(
                f"port {spec.port.value}: {spec.qualified_name} is catalogued as a mock but does not "
                f"carry {MOCK_TAG} in its class attributes and module docstring"
            )
    elif getattr(adapter_class, MOCK_TAG, False):
        raise UntaggedMockError(
            f"port {spec.port.value}: {spec.qualified_name} is catalogued as a real adapter "
            f"but is tagged {MOCK_TAG}"
        )
    return adapter_class


def _build_adapter(spec: AdapterSpec, gate: GateEnvironment) -> object:
    adapter_class = _load_adapter_class(spec)
    try:
        return adapter_class.from_environ(gate.values)
    except Exception as error:
        # Adapter errors here never embed setting values: only names and our own messages.
        raise ProviderLoadError(
            f"port {spec.port.value}: adapter {spec.qualified_name} failed to initialise "
            f"({type(error).__name__}: {error})"
        ) from error


@overload
def get_provider(
    port: Literal[ProviderPort.LLM_STREAMING], *, environ: Mapping[str, str] | None = None
) -> LlmStreamingProvider: ...
@overload
def get_provider(
    port: Literal[ProviderPort.STREAMING_ASR], *, environ: Mapping[str, str] | None = None
) -> StreamingAsrProvider: ...
@overload
def get_provider(
    port: Literal[ProviderPort.STREAMING_TTS], *, environ: Mapping[str, str] | None = None
) -> StreamingTtsProvider: ...
@overload
def get_provider(
    port: Literal[ProviderPort.NOISE_AND_TURN], *, environ: Mapping[str, str] | None = None
) -> NoiseAndTurnProvider: ...
@overload
def get_provider(
    port: Literal[ProviderPort.TELEPHONY_CONTROL], *, environ: Mapping[str, str] | None = None
) -> TelephonyControlProvider: ...
@overload
def get_provider(
    port: Literal[ProviderPort.WHATSAPP], *, environ: Mapping[str, str] | None = None
) -> WhatsappProvider: ...
@overload
def get_provider(
    port: Literal[ProviderPort.PAYMENTS], *, environ: Mapping[str, str] | None = None
) -> PaymentsProvider: ...
@overload
def get_provider(
    port: Literal[ProviderPort.DLT_DND_LOOKUP], *, environ: Mapping[str, str] | None = None
) -> DltDndLookupProvider: ...
@overload
def get_provider(
    port: Literal[ProviderPort.OBJECT_STORAGE], *, environ: Mapping[str, str] | None = None
) -> ObjectStorageProvider: ...
@overload
def get_provider(
    port: Literal[ProviderPort.KEY_MANAGEMENT], *, environ: Mapping[str, str] | None = None
) -> KeyManagementProvider: ...
@overload
def get_provider(port: ProviderPort, *, environ: Mapping[str, str] | None = None) -> Any: ...


def get_provider(port: ProviderPort, *, environ: Mapping[str, str] | None = None) -> Any:
    """Return the adapter chosen by settings, or raise ``ProviderGateError``. Never falls back."""
    gate = GateEnvironment.read(environ)
    spec = select_adapter(port, gate)
    require_mock_allowed(spec, gate)
    return _build_adapter(spec, gate)


@dataclass(frozen=True, slots=True)
class ResolvedAdapter:
    """One adapter instance and the catalog entry it came from."""

    spec: AdapterSpec
    instance: Any


class ResolvedProviders:
    """Every adapter one process resolved at start-up, kept for the life of the process."""

    def __init__(self, resolved: Mapping[ProviderPort, ResolvedAdapter]) -> None:
        self._resolved = dict(resolved)

    def adapter(self, port: ProviderPort) -> Any:
        try:
            return self._resolved[port].instance
        except KeyError:
            raise LookupError(f"port {port.value} is not resolved by this process") from None

    @property
    def llm_streaming(self) -> LlmStreamingProvider:
        return cast(LlmStreamingProvider, self.adapter(ProviderPort.LLM_STREAMING))

    @property
    def streaming_asr(self) -> StreamingAsrProvider:
        return cast(StreamingAsrProvider, self.adapter(ProviderPort.STREAMING_ASR))

    @property
    def streaming_tts(self) -> StreamingTtsProvider:
        return cast(StreamingTtsProvider, self.adapter(ProviderPort.STREAMING_TTS))

    @property
    def noise_and_turn(self) -> NoiseAndTurnProvider:
        return cast(NoiseAndTurnProvider, self.adapter(ProviderPort.NOISE_AND_TURN))

    @property
    def telephony_control(self) -> TelephonyControlProvider:
        return cast(TelephonyControlProvider, self.adapter(ProviderPort.TELEPHONY_CONTROL))

    @property
    def whatsapp(self) -> WhatsappProvider:
        return cast(WhatsappProvider, self.adapter(ProviderPort.WHATSAPP))

    @property
    def payments(self) -> PaymentsProvider:
        return cast(PaymentsProvider, self.adapter(ProviderPort.PAYMENTS))

    @property
    def dlt_dnd_lookup(self) -> DltDndLookupProvider:
        return cast(DltDndLookupProvider, self.adapter(ProviderPort.DLT_DND_LOOKUP))

    @property
    def object_storage(self) -> ObjectStorageProvider:
        return cast(ObjectStorageProvider, self.adapter(ProviderPort.OBJECT_STORAGE))

    @property
    def key_management(self) -> KeyManagementProvider:
        return cast(KeyManagementProvider, self.adapter(ProviderPort.KEY_MANAGEMENT))

    @property
    def mock_adapters(self) -> tuple[AdapterSpec, ...]:
        return tuple(item.spec for item in self._resolved.values() if item.spec.is_mock)

    def describe(self) -> list[str]:
        """One line per resolved port, naming mocks with their tag, for start-up logs."""
        lines = []
        for port, item in self._resolved.items():
            kind = MOCK_TAG if item.spec.is_mock else "real adapter"
            lines.append(f"{port.value}={item.spec.qualified_name} ({kind})")
        return lines

    async def aclose(self) -> None:
        """Close every adapter when the application stops."""
        for item in self._resolved.values():
            await item.instance.aclose()


def resolve_ports(
    ports: Iterable[ProviderPort], *, environ: Mapping[str, str] | None = None
) -> ResolvedProviders:
    """Resolve every port, so a misconfiguration fails now and names everything refused at once."""
    gate = GateEnvironment.read(environ)
    resolved: dict[ProviderPort, ResolvedAdapter] = {}
    problems: list[ProviderGateError] = []
    for port in ports:
        try:
            spec = select_adapter(port, gate)
            require_mock_allowed(spec, gate)
            instance = _build_adapter(spec, gate)
        except ProviderGateError as error:
            problems.append(error)
            continue
        resolved[port] = ResolvedAdapter(spec, instance)
    if problems:
        details = "\n".join(f"  {problem}" for problem in problems)
        raise ProviderGateError(f"{len(problems)} provider port(s) refused:\n{details}")
    return ResolvedProviders(resolved)


def resolve_named_adapter(port: ProviderPort, name: str, *, environ: Mapping[str, str] | None = None) -> Any:
    """Build the catalog adapter called ``name`` for ``port``, whatever ``PROVIDER_<PORT>`` selects.

    For an app that offers a choice of engines beside its default one. The same rules hold: the
    adapter must be in the catalog, and a mock is refused wherever mocks are refused.
    """
    gate = GateEnvironment.read(environ)
    for spec in adapters_for_port(port):
        if spec.name == name:
            require_mock_allowed(spec, gate)
            return _build_adapter(spec, gate)
    known = ", ".join(spec.name for spec in adapters_for_port(port)) or "(none)"
    raise UnknownAdapterError(f"port {port.value}: {name!r} is not a known adapter; known adapters: {known}")


def resolve_app_providers(
    app_name: AppName,
    *,
    environ: Mapping[str, str] | None = None,
    only: Iterable[ProviderPort] | None = None,
) -> ResolvedProviders:
    """Resolve every port this app owns, or only those of its ports named in ``only``."""
    owned = ports_for_app(app_name)
    if only is not None:
        wanted = set(only)
        foreign = wanted - set(owned)
        if foreign:
            names = ", ".join(sorted(port.value for port in foreign))
            raise ProviderGateError(f"{app_name} does not own port(s) {names}")
        owned = tuple(port for port in owned if port in wanted)
    return resolve_ports(owned, environ=environ)


def resolve_app_providers_or_exit(
    app_name: AppName,
    *,
    environ: Mapping[str, str] | None = None,
    only: Iterable[ProviderPort] | None = None,
) -> ResolvedProviders:
    """Start-up entry for both apps. A refusal ends the process with a non-zero exit code."""
    try:
        resolved = resolve_app_providers(app_name, environ=environ, only=only)
    except ProviderGateError as error:
        print(f"provider gate: refusing to start {app_name}", file=sys.stderr)
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
    for line in resolved.describe():
        print(f"provider gate: {app_name}: {line}", file=sys.stderr)
    return resolved


def all_mock_adapters() -> Sequence[AdapterSpec]:
    """Every mock in the catalog, for tests, CI and the founder package."""
    return tuple(spec for spec in ADAPTER_CATALOG if spec.is_mock)
