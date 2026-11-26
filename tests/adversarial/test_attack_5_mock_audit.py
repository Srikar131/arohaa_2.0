"""Doc 13 mandatory attack 5 and the mock production gate (ADR-009, SC-117, FR-09, FR-10).

Lists every service on MOCK_PROVIDER_NOT_FOR_PROD, and tries to get a mock past the gate
at each layer: the runtime gate, the settings validation, the static scan and the
production image build. The gate script is imported and its pure functions are called
directly; this module never touches Docker.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from arohha_contracts.provider_gate import (
    ADAPTER_CATALOG,
    MockProviderRefusedError,
    all_mock_adapters,
    get_provider,
    provider_variable,
    resolve_app_providers,
)
from arohha_contracts.providers import ProviderPort

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_gate_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "rt_production_mock_gate", REPO_ROOT / "scripts" / "production_mock_gate.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["rt_production_mock_gate"] = module
    spec.loader.exec_module(module)
    return module


gate = _load_gate_module()

# The full list of stand-ins, for the Founder (Doc 13 mandatory attack 5).
EXPECTED_MOCKS = {
    ("voice-orchestrator", "llm_streaming", "mock", "VertexGeminiLlmMock"),
    ("voice-orchestrator", "streaming_asr", "mock", "SarvamRealtimeAsrMock"),
    ("voice-orchestrator", "streaming_tts", "mock", "SarvamBulbulTtsMock"),
    ("voice-orchestrator", "streaming_tts", "cartesia_mock", "CartesiaSonicTtsMock"),
    ("voice-orchestrator", "noise_and_turn", "mock", "KrispSmartTurnMock"),
    ("voice-orchestrator", "telephony_control", "mock", "LiveKitPlivoTelephonyMock"),
    ("api-gateway", "whatsapp", "mock", "LocalWhatsappMock"),
    ("api-gateway", "payments", "mock", "RazorpayPaymentsMock"),
    ("api-gateway", "dlt_dnd_lookup", "mock", "LocalDltDndLookupMock"),
    ("api-gateway", "object_storage", "mock", "LocalObjectStorageMock"),
    ("api-gateway", "key_management", "mock", "LocalKmsMock"),
}


# The real adapters, added by Milestone 1 row 3 (the voice loop). Every other entry is a mock.
EXPECTED_REAL = {
    ("voice-orchestrator", "llm_streaming", "vertex", "VertexGeminiLlm"),
    ("voice-orchestrator", "streaming_asr", "sarvam", "SarvamRealtimeAsr"),
    ("voice-orchestrator", "streaming_tts", "sarvam", "SarvamBulbulTts"),
    # FR-46 (2026-11-13): engines a Control Room test call or lab request may choose by name.
    ("voice-orchestrator", "llm_streaming", "sarvam_chat", "SarvamChatLlm"),
    ("voice-orchestrator", "streaming_tts", "sarvam_clone", "SarvamCloneTts"),
    ("voice-orchestrator", "streaming_tts", "cartesia", "CartesiaSonicTts"),
    # Phases 1-5 India-resident gateway adapters.
    ("api-gateway", "whatsapp", "meta_cloud", "MetaWhatsappCloudProvider"),
    ("api-gateway", "payments", "razorpay", "RazorpayPaymentsProvider"),
    ("api-gateway", "dlt_dnd_lookup", "india_dlt", "IndiaDltDndLookupProvider"),
    ("api-gateway", "object_storage", "gcp_gcs", "GcsObjectStorageProvider"),
    ("api-gateway", "key_management", "gcp_kms", "GcpKmsProvider"),
}


def test_every_port_has_a_listed_mock_and_the_real_adapters_are_listed() -> None:
    catalog = {(spec.app, spec.port.value, spec.name, spec.class_name) for spec in all_mock_adapters()}
    assert catalog == EXPECTED_MOCKS
    real = {
        (spec.app, spec.port.value, spec.name, spec.class_name)
        for spec in ADAPTER_CATALOG
        if not spec.is_mock
    }
    assert real == EXPECTED_REAL, "a real adapter was added or removed: update the list for the Founder"
    assert {spec.port for spec in ADAPTER_CATALOG} == set(ProviderPort)


def test_the_files_on_disk_match_the_list() -> None:
    classes, problems = gate.enumerate_mock_classes(REPO_ROOT)
    assert not problems, problems
    adapters = {item.name for item in classes if item.is_adapter}
    assert adapters == {name for *_, name in EXPECTED_MOCKS}
    assert not gate.catalog_problems(REPO_ROOT, classes)


@pytest.mark.parametrize("allow", ["true", "True", "TRUE", "1", "yes", "false", "", None])
@pytest.mark.parametrize("spec", all_mock_adapters(), ids=lambda s: s.class_name)
def test_runtime_gate_refuses_every_mock_in_production(spec, allow) -> None:  # type: ignore[no-untyped-def]
    environ = {"APP_ENV": "production", provider_variable(spec.port): spec.name}
    if allow is not None:
        environ["ALLOW_MOCK_PROVIDERS"] = allow
    with pytest.raises(MockProviderRefusedError):
        get_provider(spec.port, environ=environ)


@pytest.mark.parametrize("allow", ["True", "TRUE", "1", "yes", "tru", " true", "true ", "", None])
def test_only_the_exact_true_string_allows_a_mock_outside_production(allow: str | None) -> None:
    spec = next(iter(all_mock_adapters()))
    environ = {"APP_ENV": "development", provider_variable(spec.port): spec.name}
    if allow is not None:
        environ["ALLOW_MOCK_PROVIDERS"] = allow
    with pytest.raises(MockProviderRefusedError):
        get_provider(spec.port, environ=environ)


def test_a_catalogued_mock_cannot_masquerade_as_real() -> None:
    """The catalog is the only way to select an adapter, and a mock entry cannot be flagged real."""
    from arohha_contracts import provider_gate

    fake = provider_gate.AdapterSpec(
        port=ProviderPort.WHATSAPP,
        name="totally_real",
        module="mocks.whatsapp",
        class_name="LocalWhatsappMock",
        is_mock=False,
        app="api-gateway",
    )
    # The real-adapter path refuses any class that carries the tag at load time.
    sys.path.insert(0, str(REPO_ROOT / "apps" / "api-gateway"))
    sys.modules.pop("mocks", None)
    sys.modules.pop("mocks.whatsapp", None)
    try:
        with pytest.raises(provider_gate.UntaggedMockError):
            provider_gate._load_adapter_class(fake)
    finally:
        sys.path.remove(str(REPO_ROOT / "apps" / "api-gateway"))
        sys.modules.pop("mocks", None)
        sys.modules.pop("mocks.whatsapp", None)
        # Restore the voice-orchestrator mocks package for later tests in this session.
        import mocks.streaming_tts  # noqa: F401


@pytest.mark.parametrize("app_env", ["Production", "PRODUCTION", "prod", "production ", "prd"])
def test_settings_validation_rejects_every_other_spelling_of_production(
    app_env: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate compares APP_ENV to the exact string 'production'. Every other spelling must not start.

    get_provider alone allows a mock when APP_ENV is one of these and ALLOW_MOCK_PROVIDERS is
    true, so this settings validation is the control that actually refuses them. The worker
    and the gateway both load these settings at start-up.
    """
    from pydantic import ValidationError

    sys.path.insert(0, str(REPO_ROOT / "apps" / "voice-orchestrator"))
    sys.modules.pop("settings", None)
    try:
        import settings as voice_settings_module

        monkeypatch.setenv("APP_ENV", app_env)
        monkeypatch.setenv("ALLOW_MOCK_PROVIDERS", "true")
        monkeypatch.setenv("LIVEKIT_URL", "ws://localhost:7880")
        monkeypatch.setenv("LIVEKIT_API_KEY", "synthetic-key")
        monkeypatch.setenv("LIVEKIT_API_SECRET", "synthetic-secret")
        with pytest.raises(ValidationError):
            voice_settings_module.Settings()
    finally:
        sys.path.remove(str(REPO_ROOT / "apps" / "voice-orchestrator"))
        sys.modules.pop("settings", None)


def _problems_for(tmp_path: Path, rel_path: str, source: str) -> list[object]:
    target = tmp_path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source, encoding="utf-8")
    problems, scanned = gate.static_import_problems(tmp_path)
    assert scanned >= 1
    return [p.detail for p in problems]


@pytest.mark.parametrize(
    "source",
    [
        "import mocks.streaming_tts\n",
        "from mocks.streaming_tts import SarvamBulbulTtsMock\n",
        "from ..mocks.payments import RazorpayPaymentsMock\n",
        "import importlib\nimportlib.import_module('mocks.streaming_asr')\n",
        "__import__('mocks.streaming_asr')\n",
        "MODULE = 'mocks.key_management'\n",
        "class Sneaky:\n    MOCK_PROVIDER_NOT_FOR_PROD = True\n",
    ],
    ids=[
        "import",
        "from_import",
        "relative_from",
        "import_module_literal",
        "dunder_import",
        "module_name_string",
        "tagged_class",
    ],
)
def test_static_scan_catches_direct_ways_of_importing_a_mock(tmp_path: Path, source: str) -> None:
    assert _problems_for(tmp_path, "apps/voice-orchestrator/pipeline/evil.py", source)


def test_static_scan_catches_a_relative_import_of_the_mocks_package(tmp_path: Path) -> None:
    """RT-24: ``from . import mocks`` is a mock import that the scan does not flag.

    ADR-009 says the gate fails if a mock is importable from production code. The AST scan
    checks ``ImportFrom.module`` and never the alias names, and this form has module None.
    The production image has no mocks directory (see below), so this is the static layer
    being weaker than the docstring says, not a live path.
    """
    assert _problems_for(tmp_path, "apps/voice-orchestrator/pipeline/evil.py", "from . import mocks\n")


@pytest.mark.parametrize(
    ("name", "body", "expected"),
    [
        (".env.production", "APP_ENV=production\nALLOW_MOCK_PROVIDERS=true\n", True),
        (".env.prod", "ALLOW_MOCK_PROVIDERS=true\n", True),
        ("deploy.env", "APP_ENV=production\nALLOW_MOCK_PROVIDERS=false\nPROVIDER_PAYMENTS=mock\n", True),
        ("production.env.template", "APP_ENV=production\n", True),
        (".env.production", "APP_ENV=production\nALLOW_MOCK_PROVIDERS=false\n", False),
    ],
    ids=["allow_true", "prod_file_without_setting", "selects_mock", "template_missing_value", "clean"],
)
def test_production_env_files_are_checked(tmp_path: Path, name: str, body: str, expected: bool) -> None:
    (tmp_path / name).write_text(body, encoding="utf-8")
    problems, production_files = gate.production_env_problems(tmp_path)
    assert production_files, f"{name} was not recognised as a production env file"
    assert bool(problems) is expected, problems


def test_real_template_passes_the_env_check() -> None:
    problems, production_files = gate.production_env_problems(REPO_ROOT / "infra" / "docker")
    assert not problems, problems
    assert any(path.name == "production.env.template" for path in production_files)


@pytest.mark.parametrize("name", ["voice-orchestrator.Dockerfile", "api-gateway.Dockerfile"])
def test_production_image_build_cannot_contain_a_mock(name: str) -> None:
    text = (REPO_ROOT / "infra" / "docker" / name).read_text(encoding="utf-8")
    # The production stage takes the app from a pruned stage, never from the build context.
    production_stage = text[text.index("AS production\n") :]
    assert "COPY --from=production-source /srv/app /srv/app" in production_stage
    assert "COPY apps/" not in production_stage
    assert "RUN rm -rf /srv/app/mocks" in text
    assert "APP_ENV=production" in production_stage
    assert "ALLOW_MOCK_PROVIDERS=false" in production_stage


def test_apps_resolve_ports_through_the_gate_at_start_up() -> None:
    """Both entry points call the gate before anything else (ADR-009)."""
    worker = (REPO_ROOT / "apps" / "voice-orchestrator" / "worker.py").read_text(encoding="utf-8")
    gateway = (REPO_ROOT / "apps" / "api-gateway" / "main.py").read_text(encoding="utf-8")
    assert "resolve_app_providers_or_exit(VOICE_ORCHESTRATOR_APP, only=CALL_PORTS)" in worker
    assert "resolve_app_providers_or_exit(API_GATEWAY_APP)" in gateway
    assert worker.index(
        "resolve_app_providers_or_exit(VOICE_ORCHESTRATOR_APP, only=CALL_PORTS)"
    ) < worker.index("load_settings()")


def test_resolving_all_mocks_in_production_refuses_and_names_them() -> None:
    from arohha_contracts.provider_gate import ProviderGateError

    with pytest.raises(ProviderGateError) as error:
        resolve_app_providers(
            "voice-orchestrator", environ={"APP_ENV": "production", "ALLOW_MOCK_PROVIDERS": "true"}
        )
    message = str(error.value)
    for class_name in (
        "VertexGeminiLlmMock",
        "SarvamRealtimeAsrMock",
        "SarvamBulbulTtsMock",
        "KrispSmartTurnMock",
        "LiveKitPlivoTelephonyMock",
    ):
        assert class_name in message
