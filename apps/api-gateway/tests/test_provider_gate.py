"""The provider gate (ADR-009, SC-117), exercised with the gateway's real mock adapters."""

from __future__ import annotations

import sys
import types
from typing import cast

import pytest
from mocks.key_management import LocalKmsMock
from mocks.whatsapp import LocalWhatsappMock

from arohha_contracts import provider_gate
from arohha_contracts.provider_gate import (
    ADAPTER_CATALOG,
    API_GATEWAY_APP,
    VOICE_ORCHESTRATOR_APP,
    AdapterSpec,
    MockProviderRefusedError,
    ProviderGateError,
    ProviderLoadError,
    UnknownAdapterError,
    UntaggedMockError,
    all_mock_adapters,
    get_provider,
    ports_for_app,
    provider_variable,
    resolve_app_providers,
    resolve_app_providers_or_exit,
    resolve_ports,
)
from arohha_contracts.providers import PORT_PROTOCOLS, ProviderPort

DEV = {
    "APP_ENV": "development",
    "ALLOW_MOCK_PROVIDERS": "true",
    "DATABASE_URL": "postgresql://arohha_app:synthetic@127.0.0.1:1/arohha_local",
}


def test_every_port_has_a_mock_and_belongs_to_exactly_one_app() -> None:
    gateway = set(ports_for_app(API_GATEWAY_APP))
    voice = set(ports_for_app(VOICE_ORCHESTRATOR_APP))
    assert gateway | voice == set(ProviderPort)
    assert not gateway & voice
    assert {spec.port for spec in all_mock_adapters()} == set(ProviderPort)
    for port in ProviderPort:
        assert any(spec.is_mock for spec in ADAPTER_CATALOG if spec.port is port)


def test_gateway_ports_are_the_control_plane() -> None:
    assert set(ports_for_app(API_GATEWAY_APP)) == {
        ProviderPort.WHATSAPP,
        ProviderPort.PAYMENTS,
        ProviderPort.DLT_DND_LOOKUP,
        ProviderPort.OBJECT_STORAGE,
        ProviderPort.KEY_MANAGEMENT,
    }


@pytest.mark.parametrize("port", ports_for_app(API_GATEWAY_APP))
def test_development_defaults_resolve_a_mock(port: ProviderPort) -> None:
    adapter = get_provider(port, environ=DEV)
    assert adapter.MOCK_PROVIDER_NOT_FOR_PROD is True
    assert isinstance(adapter, PORT_PROTOCOLS[port])


@pytest.mark.parametrize("port", ports_for_app(API_GATEWAY_APP))
def test_an_explicit_adapter_name_is_honoured(port: ProviderPort) -> None:
    adapter = get_provider(port, environ={**DEV, provider_variable(port): "mock"})
    assert adapter.MOCK_PROVIDER_NOT_FOR_PROD is True


@pytest.mark.parametrize("port", ports_for_app(API_GATEWAY_APP))
@pytest.mark.parametrize("allow", ["true", "false", "True", "1", "yes", ""])
def test_production_refuses_every_mock_whatever_allow_says(port: ProviderPort, allow: str) -> None:
    with pytest.raises(MockProviderRefusedError) as refused:
        get_provider(port, environ={**DEV, "APP_ENV": "production", "ALLOW_MOCK_PROVIDERS": allow})
    spec = next(item for item in ADAPTER_CATALOG if item.port is port and item.name == "mock")
    assert spec.class_name in str(refused.value)
    assert "SC-117" in str(refused.value)


@pytest.mark.parametrize("allow", ["false", "True", "TRUE", "1", "yes", "on", ""])
def test_anything_but_the_exact_string_true_refuses_a_mock(allow: str) -> None:
    with pytest.raises(MockProviderRefusedError) as refused:
        get_provider(ProviderPort.WHATSAPP, environ={**DEV, "ALLOW_MOCK_PROVIDERS": allow})
    assert LocalWhatsappMock.__name__ in str(refused.value)


def test_a_missing_allow_variable_refuses_a_mock() -> None:
    environ = {key: value for key, value in DEV.items() if key != "ALLOW_MOCK_PROVIDERS"}
    with pytest.raises(MockProviderRefusedError):
        get_provider(ProviderPort.PAYMENTS, environ=environ)


def test_refusal_happens_before_the_mock_module_is_imported() -> None:
    sys.modules.pop("mocks.payments", None)
    with pytest.raises(MockProviderRefusedError):
        get_provider(ProviderPort.PAYMENTS, environ={"APP_ENV": "production", "ALLOW_MOCK_PROVIDERS": "true"})
    assert "mocks.payments" not in sys.modules


def test_an_unknown_adapter_name_stops_start_up() -> None:
    with pytest.raises(UnknownAdapterError, match="no-such-vendor"):
        get_provider(
            ProviderPort.PAYMENTS, environ={**DEV, provider_variable(ProviderPort.PAYMENTS): "no-such-vendor"}
        )


def test_a_missing_required_setting_fails_at_start_up_not_first_use() -> None:
    environ = {key: value for key, value in DEV.items() if key != "DATABASE_URL"}
    with pytest.raises(ProviderLoadError, match="DATABASE_URL"):
        get_provider(ProviderPort.WHATSAPP, environ=environ)


def test_resolving_every_port_names_every_refused_mock_at_once() -> None:
    environ = {"APP_ENV": "production", "ALLOW_MOCK_PROVIDERS": "true"}
    with pytest.raises(ProviderGateError) as refused:
        resolve_ports(ports_for_app(API_GATEWAY_APP), environ=environ)
    message = str(refused.value)
    for spec in (spec for spec in all_mock_adapters() if spec.app == API_GATEWAY_APP and spec.name == "mock"):
        assert spec.class_name in message


def test_resolved_providers_expose_each_port_and_close_cleanly() -> None:
    resolved = resolve_app_providers(API_GATEWAY_APP, environ=DEV)
    assert isinstance(resolved.key_management, LocalKmsMock)
    assert isinstance(resolved.whatsapp, LocalWhatsappMock)
    assert {spec.port for spec in resolved.mock_adapters} == set(ports_for_app(API_GATEWAY_APP))
    lines = resolved.describe()
    assert len(lines) == len(ports_for_app(API_GATEWAY_APP))
    assert all("MOCK_PROVIDER_NOT_FOR_PROD" in line for line in lines)
    with pytest.raises(LookupError):
        resolved.adapter(ProviderPort.LLM_STREAMING)


async def test_resolved_providers_close_their_adapters() -> None:
    resolved = resolve_app_providers(API_GATEWAY_APP, environ=DEV)
    await resolved.aclose()
    assert resolved.key_management.closed is True  # type: ignore[attr-defined]


def test_exit_on_refusal_stops_the_process_with_a_readable_message(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as stopped:
        resolve_app_providers_or_exit(
            API_GATEWAY_APP, environ={"APP_ENV": "production", "ALLOW_MOCK_PROVIDERS": "true"}
        )
    assert stopped.value.code == 1
    captured = capsys.readouterr()
    assert "refusing to start api-gateway" in captured.err
    assert "LocalWhatsappMock" in captured.err
    assert "LocalKmsMock" in captured.err


def test_start_up_logs_every_adapter_and_its_mock_tag(capsys: pytest.CaptureFixture[str]) -> None:
    resolve_app_providers_or_exit(API_GATEWAY_APP, environ=DEV)
    captured = capsys.readouterr()
    assert "whatsapp=mocks.whatsapp:LocalWhatsappMock (MOCK_PROVIDER_NOT_FOR_PROD)" in captured.err


def _fake_module(name: str, doc: str | None, cls_factory: type) -> None:
    module = types.ModuleType(name, doc=doc)
    module.__dict__[cls_factory.__name__] = cls_factory
    sys.modules[name] = module


class _Untagged:
    @classmethod
    def from_environ(cls, environ: object) -> _Untagged:
        return cls()

    async def aclose(self) -> None:
        return None


class _Tagged(_Untagged):
    MOCK_PROVIDER_NOT_FOR_PROD = True


def _spec(module: str, class_name: str, *, is_mock: bool) -> AdapterSpec:
    return AdapterSpec(
        port=ProviderPort.PAYMENTS,
        name="fake",
        module=module,
        class_name=class_name,
        is_mock=is_mock,
        app=API_GATEWAY_APP,
    )


def test_a_catalogued_mock_without_the_tag_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_module("mocks_fake_untagged", "MOCK_PROVIDER_NOT_FOR_PROD", _Untagged)
    monkeypatch.setattr(
        provider_gate, "ADAPTER_CATALOG", (_spec("mocks_fake_untagged", "_Untagged", is_mock=True),)
    )
    with pytest.raises(UntaggedMockError, match="MOCK_PROVIDER_NOT_FOR_PROD"):
        get_provider(ProviderPort.PAYMENTS, environ={**DEV, provider_variable(ProviderPort.PAYMENTS): "fake"})


def test_a_tagged_mock_module_docstring_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_module("mocks_fake_no_doc", "no tag here", _Tagged)
    monkeypatch.setattr(
        provider_gate, "ADAPTER_CATALOG", (_spec("mocks_fake_no_doc", "_Tagged", is_mock=True),)
    )
    with pytest.raises(UntaggedMockError):
        get_provider(ProviderPort.PAYMENTS, environ={**DEV, provider_variable(ProviderPort.PAYMENTS): "fake"})


def test_a_real_adapter_entry_pointing_at_a_tagged_class_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_module("real_adapter_fake", "real", _Tagged)
    monkeypatch.setattr(
        provider_gate, "ADAPTER_CATALOG", (_spec("real_adapter_fake", "_Tagged", is_mock=False),)
    )
    with pytest.raises(UntaggedMockError):
        get_provider(
            ProviderPort.PAYMENTS,
            environ={"APP_ENV": "production", provider_variable(ProviderPort.PAYMENTS): "fake"},
        )


def test_a_real_adapter_is_allowed_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_module("real_adapter_ok", "real", _Untagged)
    monkeypatch.setattr(
        provider_gate, "ADAPTER_CATALOG", (_spec("real_adapter_ok", "_Untagged", is_mock=False),)
    )
    adapter = cast(
        "object",
        get_provider(
            ProviderPort.PAYMENTS,
            environ={
                "APP_ENV": "production",
                "ALLOW_MOCK_PROVIDERS": "false",
                provider_variable(ProviderPort.PAYMENTS): "fake",
            },
        ),
    )
    assert isinstance(adapter, _Untagged)


def test_a_missing_adapter_module_stops_start_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        provider_gate, "ADAPTER_CATALOG", (_spec("definitely_not_a_module_anywhere", "Nope", is_mock=False),)
    )
    with pytest.raises(ProviderLoadError, match="cannot be imported"):
        get_provider(
            ProviderPort.PAYMENTS,
            environ={"APP_ENV": "production", provider_variable(ProviderPort.PAYMENTS): "fake"},
        )
