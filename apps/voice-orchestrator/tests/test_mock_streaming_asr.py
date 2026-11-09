"""The Sarvam Realtime ASR mock: endpointing, transcripts, vendor rules and chaos (P0-V2 Q2, Q3)."""

from __future__ import annotations

import pytest
from mocks.chaos import ChaosProfile
from mocks.streaming_asr import SarvamRealtimeAsrMock

from arohha_contracts.providers import (
    AsrConfigUpdate,
    AsrEvent,
    AsrFinalTranscript,
    AsrPartialTranscript,
    AsrSessionClosed,
    AsrSessionConfig,
    AsrSpeechStarted,
    ProviderRejectedError,
    ProviderUnavailableError,
    StreamingAsrProvider,
)

# 100 ms of 8 kHz linear16, loud enough to count as speech.
SPEECH = b"\xff\x7f\x00\x00" * 400
SILENCE = b"\x00\x00" * 800


def config(**overrides: object) -> AsrSessionConfig:
    values: dict[str, object] = {"model": "saaras:v3-realtime", "language_code": "te-IN"}
    values.update(overrides)
    return AsrSessionConfig(**values)  # type: ignore[arg-type]


def test_mock_conforms_to_the_port() -> None:
    adapter: StreamingAsrProvider = SarvamRealtimeAsrMock()
    assert isinstance(adapter, StreamingAsrProvider)


async def drain(session: object, count: int) -> list[AsrEvent]:
    events: list[AsrEvent] = []
    stream = session.events()  # type: ignore[attr-defined]
    for _ in range(count):
        events.append(await stream.__anext__())
    return events


async def test_manual_endpointing_flow() -> None:
    mock = SarvamRealtimeAsrMock()
    mock.queue_utterance("నాకు అపాయింట్‌మెంట్ కావాలి", partials=("నాకు", "నాకు అపాయింట్‌మెంట్"))
    session = await mock.open_session(config())
    await session.speech_start()
    for _ in range(5):
        await session.send_audio(SPEECH)
    await session.speech_end()
    events = await drain(session, 4)
    assert isinstance(events[0], AsrSpeechStarted)
    partials = [event for event in events if isinstance(event, AsrPartialTranscript)]
    assert [event.text for event in partials] == ["నాకు", "నాకు అపాయింట్‌మెంట్"]
    finals = [event for event in events if isinstance(event, AsrFinalTranscript)]
    assert len(finals) == 1
    assert finals[0].text == "నాకు అపాయింట్‌మెంట్ కావాలి"
    assert finals[0].language is None
    await session.aclose()


async def test_vad_endpointing_uses_the_silence_window() -> None:
    mock = SarvamRealtimeAsrMock()
    mock.queue_utterance("Hello there", partials=("Hello",))
    session = await mock.open_session(
        config(endpointing="vad", silence_duration_ms=200, language_code="en-IN")
    )
    await session.send_audio(SPEECH)
    await session.send_audio(SPEECH)
    await session.send_audio(SPEECH)
    await session.send_audio(SILENCE)
    await session.send_audio(SILENCE)
    await session.send_audio(SILENCE)
    events = await drain(session, 3)
    assert isinstance(events[0], AsrSpeechStarted)
    assert isinstance(events[-1], AsrFinalTranscript)
    assert events[-1].text == "Hello there"
    await session.aclose()


async def test_flush_finalizes_the_current_utterance() -> None:
    mock = SarvamRealtimeAsrMock()
    session = await mock.open_session(config())
    await session.speech_start()
    await session.send_audio(SPEECH)
    await session.flush()
    events = await drain(session, 2)
    assert isinstance(events[-1], AsrFinalTranscript)
    assert events[-1].text
    await session.aclose()


async def test_auto_language_reports_the_detected_language() -> None:
    mock = SarvamRealtimeAsrMock()
    mock.queue_utterance("नमस्ते", language="hi-IN")
    session = await mock.open_session(config(language_code="auto"))
    await session.speech_start()
    await session.speech_end()
    events = await drain(session, 2)
    final = events[-1]
    assert isinstance(final, AsrFinalTranscript)
    assert final.language == "hi-IN"
    await session.aclose()


async def test_simulated_stream_type_produces_no_partials() -> None:
    mock = SarvamRealtimeAsrMock()
    mock.queue_utterance("Hello there friend", language=None)
    session = await mock.open_session(config(stream_type="simulated", language_code="en-IN"))
    await session.speech_start()
    for _ in range(5):
        await session.send_audio(SPEECH)
    await session.speech_end()
    events = await drain(session, 2)
    assert not any(isinstance(event, AsrPartialTranscript) for event in events)
    await session.aclose()


async def test_config_update_applies_to_the_next_utterance() -> None:
    mock = SarvamRealtimeAsrMock()
    session = await mock.open_session(config())
    await session.update_config(AsrConfigUpdate(mode="codemix", language_code="hi-IN"))
    await session.speech_start()
    await session.speech_end()
    events = await drain(session, 2)
    final = events[-1]
    assert isinstance(final, AsrFinalTranscript)
    assert final.text
    await session.aclose()


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"model": "saaras:v2.5"}, "unknown realtime model"),
        ({"sample_rate_hz": 44100}, "8000 or 16000"),
        ({"keyterms": ("cleaning",)}, "keyterms are saaras:v4 only"),
    ],
)
async def test_vendor_rules_close_with_code_4000(overrides: dict[str, object], fragment: str) -> None:
    mock = SarvamRealtimeAsrMock()
    with pytest.raises(ProviderRejectedError, match=fragment) as rejected:
        await mock.open_session(config(**overrides))
    assert rejected.value.vendor_code == 4000


async def test_keyterms_are_accepted_on_saaras_v4() -> None:
    mock = SarvamRealtimeAsrMock()
    session = await mock.open_session(config(model="saaras:v4", keyterms=("cleaning",)))
    assert session is not None
    await session.aclose()


async def test_inactivity_closes_with_1008() -> None:
    now = [1000.0]
    mock = SarvamRealtimeAsrMock(inactivity_timeout_s=10, clock=lambda: now[0])
    session = await mock.open_session(config())
    now[0] += 11
    with pytest.raises(ProviderUnavailableError) as closed:
        await session.send_audio(SPEECH)
    assert closed.value.vendor_code == 1008
    events = await drain(session, 1)
    assert events == [AsrSessionClosed(close_code=1008, reason="Inactivity timeout")]


async def test_ping_keeps_the_session_alive() -> None:
    now = [1000.0]
    mock = SarvamRealtimeAsrMock(inactivity_timeout_s=10, clock=lambda: now[0])
    session = await mock.open_session(config())
    now[0] += 9
    await session.ping()
    now[0] += 9
    await session.send_audio(SPEECH)
    await session.aclose()


async def test_chaos_drops_the_socket_and_the_session_closes() -> None:
    chaos = ChaosProfile()
    mock = SarvamRealtimeAsrMock(chaos=chaos)
    session = await mock.open_session(config())
    chaos.fail_next = 1
    with pytest.raises(ProviderUnavailableError):
        await session.send_audio(SPEECH)
    with pytest.raises(ProviderUnavailableError):
        await session.send_audio(SPEECH)
    events = await drain(session, 1)
    assert isinstance(events[0], AsrSessionClosed)


async def test_chaos_can_fail_session_open() -> None:
    mock = SarvamRealtimeAsrMock(
        chaos=ChaosProfile(fail_next=1, failure_kind="rate_limited", failure_vendor_code=1003)
    )
    from arohha_contracts.providers import ProviderRateLimitedError

    with pytest.raises(ProviderRateLimitedError) as limited:
        await mock.open_session(config())
    assert limited.value.vendor_code == 1003
