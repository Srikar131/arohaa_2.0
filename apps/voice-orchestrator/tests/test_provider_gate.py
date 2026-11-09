"""The provider gate as the voice worker uses it (ADR-009, SC-117)."""

from __future__ import annotations

import pytest
from mocks.llm_streaming import VertexGeminiLlmMock
from mocks.streaming_tts import CartesiaSonicTtsMock, SarvamBulbulTtsMock

from arohha_contracts.provider_gate import (
    VOICE_ORCHESTRATOR_APP,
    MockProviderRefusedError,
    get_provider,
    ports_for_app,
    provider_variable,
    resolve_app_providers,
)
from arohha_contracts.providers import PORT_PROTOCOLS, ProviderPort

DEV = {"APP_ENV": "development", "ALLOW_MOCK_PROVIDERS": "true"}


def test_voice_ports_are_the_voice_path() -> None:
    assert set(ports_for_app(VOICE_ORCHESTRATOR_APP)) == {
        ProviderPort.LLM_STREAMING,
        ProviderPort.STREAMING_ASR,
        ProviderPort.STREAMING_TTS,
        ProviderPort.NOISE_AND_TURN,
        ProviderPort.TELEPHONY_CONTROL,
    }


@pytest.mark.parametrize("port", ports_for_app(VOICE_ORCHESTRATOR_APP))
def test_development_defaults_resolve_a_conforming_mock(port: ProviderPort) -> None:
    adapter = get_provider(port, environ=DEV)
    assert adapter.MOCK_PROVIDER_NOT_FOR_PROD is True
    assert isinstance(adapter, PORT_PROTOCOLS[port])


@pytest.mark.parametrize("port", ports_for_app(VOICE_ORCHESTRATOR_APP))
@pytest.mark.parametrize("allow", ["true", "false", ""])
def test_production_refuses_every_voice_mock(port: ProviderPort, allow: str) -> None:
    with pytest.raises(MockProviderRefusedError) as refused:
        get_provider(port, environ={"APP_ENV": "production", "ALLOW_MOCK_PROVIDERS": allow})
    assert "SC-117" in str(refused.value)


def test_sarvam_is_the_default_tts_and_cartesia_needs_an_explicit_choice() -> None:
    default = get_provider(ProviderPort.STREAMING_TTS, environ=DEV)
    assert isinstance(default, SarvamBulbulTtsMock)
    chosen = get_provider(
        ProviderPort.STREAMING_TTS,
        environ={**DEV, provider_variable(ProviderPort.STREAMING_TTS): "cartesia_mock"},
    )
    assert isinstance(chosen, CartesiaSonicTtsMock)


def test_resolving_the_worker_ports_returns_all_five_mocks() -> None:
    resolved = resolve_app_providers(VOICE_ORCHESTRATOR_APP, environ=DEV)
    assert isinstance(resolved.llm_streaming, VertexGeminiLlmMock)
    assert len(resolved.mock_adapters) == 5
