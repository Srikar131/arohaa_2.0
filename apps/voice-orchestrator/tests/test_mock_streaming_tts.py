"""The Sarvam Bulbul and Cartesia TTS mocks (P0-V2 Q4, Q6, FR-08, SC-145)."""

from __future__ import annotations

import pytest
from mocks.chaos import ChaosProfile
from mocks.streaming_tts import CartesiaSonicTtsMock, SarvamBulbulTtsMock

from arohha_contracts.providers import (
    CARTESIA_TTS_MODEL,
    SARVAM_TTS_MODEL,
    DataResidency,
    ProviderRejectedError,
    ProviderUnavailableError,
    StreamingTtsProvider,
    TtsAudioChunk,
    TtsEvent,
    TtsSessionClosed,
    TtsSessionConfig,
    TtsUtteranceDone,
    TtsWordTimestamp,
)


def sarvam_config(**overrides: object) -> TtsSessionConfig:
    values: dict[str, object] = {
        "model": SARVAM_TTS_MODEL,
        "language_code": "te-IN",
        "speaker": "kavitha_te_conversation",
    }
    values.update(overrides)
    return TtsSessionConfig(**values)  # type: ignore[arg-type]


def cartesia_config(**overrides: object) -> TtsSessionConfig:
    values: dict[str, object] = {
        "model": CARTESIA_TTS_MODEL,
        "language_code": "te",
        "speaker": "voice-id",
        "codec": "pcm_s16le",
    }
    values.update(overrides)
    return TtsSessionConfig(**values)  # type: ignore[arg-type]


def test_mocks_conform_to_the_port() -> None:
    sarvam: StreamingTtsProvider = SarvamBulbulTtsMock()
    cartesia: StreamingTtsProvider = CartesiaSonicTtsMock()
    assert isinstance(sarvam, StreamingTtsProvider)
    assert isinstance(cartesia, StreamingTtsProvider)


async def events_until_done(session: object) -> list[TtsEvent]:
    events: list[TtsEvent] = []
    async for event in session.events():  # type: ignore[attr-defined]
        events.append(event)
        if isinstance(event, TtsUtteranceDone):
            break
    return events


async def test_sarvam_synthesizes_only_after_flush_with_timed_audio() -> None:
    session = await SarvamBulbulTtsMock().open_session(sarvam_config(codec="linear16"))
    await session.send_text("నమస్కారం")
    await session.flush()
    events = await events_until_done(session)
    chunks = [event for event in events if isinstance(event, TtsAudioChunk)]
    assert chunks
    assert all(chunk.sample_rate_hz == 8000 and chunk.codec == "linear16" for chunk in chunks)
    assert [chunk.sequence for chunk in chunks] == list(range(len(chunks)))
    done = events[-1]
    assert isinstance(done, TtsUtteranceDone)
    assert done.characters == len("నమస్కారం")
    assert done.audio_ms >= 20 * len(chunks) - 20


async def test_wav_output_starts_with_a_riff_header() -> None:
    session = await SarvamBulbulTtsMock().open_session(sarvam_config(codec="wav"))
    await session.send_text("hello")
    await session.flush()
    first = next(event for event in await events_until_done(session) if isinstance(event, TtsAudioChunk))
    assert first.audio.startswith(b"RIFF")


async def test_text_limits_match_the_websocket_api() -> None:
    session = await SarvamBulbulTtsMock().open_session(sarvam_config())
    with pytest.raises(ProviderRejectedError):
        await session.send_text("")
    with pytest.raises(ProviderRejectedError):
        await session.send_text("x" * 2501)
    await session.send_text("x" * 2500)


@pytest.mark.parametrize(
    "overrides",
    [
        {"model": "bulbul:v9"},
        {"sample_rate_hz": 44100},
        {"codec": "mulaw"},
        {"language_code": "xx-IN"},
        {"pace": 3.0},
        {"speaker": ""},
        {"word_timestamps": True},
    ],
)
async def test_sarvam_vendor_rules_are_enforced(overrides: dict[str, object]) -> None:
    with pytest.raises(ProviderRejectedError):
        await SarvamBulbulTtsMock().open_session(sarvam_config(**overrides))


async def test_sarvam_closes_after_a_minute_of_inactivity() -> None:
    now = [100.0]
    session = await SarvamBulbulTtsMock(clock=lambda: now[0]).open_session(sarvam_config())
    now[0] += 61
    with pytest.raises(ProviderUnavailableError) as closed:
        await session.send_text("hello")
    assert closed.value.vendor_code == 1000


async def test_sarvam_ping_keeps_the_socket_open() -> None:
    now = [100.0]
    session = await SarvamBulbulTtsMock(clock=lambda: now[0]).open_session(sarvam_config())
    now[0] += 59
    await session.ping()
    now[0] += 59
    await session.send_text("hello")


async def test_chaos_mid_audio_drop_ends_the_session() -> None:
    session = await SarvamBulbulTtsMock(chaos=ChaosProfile(stream_break_after_chunks=1)).open_session(
        sarvam_config(codec="linear16")
    )
    await session.send_text("a sentence long enough for many frames")
    await session.flush()
    events = [event async for event in session.events()]
    assert any(isinstance(event, TtsAudioChunk) for event in events)
    assert isinstance(events[-1], TtsSessionClosed)
    assert events[-1].close_code == 1011


async def test_chaos_failure_at_synthesis_ends_the_session() -> None:
    chaos = ChaosProfile(fail_next=0)
    session = await SarvamBulbulTtsMock(chaos=chaos).open_session(sarvam_config())
    await session.send_text("hello")
    await session.flush()
    chaos.fail_next = 1
    events = [event async for event in session.events()]
    assert isinstance(events[-1], TtsSessionClosed)


def test_cartesia_is_never_a_failover_path_and_not_india_bound() -> None:
    cartesia = CartesiaSonicTtsMock()
    assert cartesia.failover_eligible is False
    assert cartesia.residency == DataResidency.UNVERIFIED_OUTSIDE_INDIA
    assert cartesia.supports_word_timestamps is True
    sarvam = SarvamBulbulTtsMock()
    assert sarvam.failover_eligible is True
    assert sarvam.residency == DataResidency.INDIA
    assert sarvam.supports_word_timestamps is False


async def test_cartesia_requires_the_pinned_snapshot() -> None:
    with pytest.raises(ProviderRejectedError, match=r"sonic-3.6-2026-08-27"):
        await CartesiaSonicTtsMock().open_session(cartesia_config(model="sonic-3.6"))


async def test_cartesia_emits_word_timestamps_when_requested() -> None:
    session = await CartesiaSonicTtsMock().open_session(cartesia_config(word_timestamps=True))
    await session.send_text("నమస్కారం మిత్రమా")
    await session.flush()
    events = await events_until_done(session)
    words = [event for event in events if isinstance(event, TtsWordTimestamp)]
    assert [word.word for word in words] == ["నమస్కారం", "మిత్రమా"]
    assert words[0].end_ms <= words[1].start_ms


async def test_cartesia_output_formats_are_limited_to_pcm() -> None:
    with pytest.raises(ProviderRejectedError):
        await CartesiaSonicTtsMock().open_session(cartesia_config(codec="pcm_mulaw"))
