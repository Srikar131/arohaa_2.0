"""The TTS clients against scripted sockets: message shapes, first-audio timing, errors and reconnects."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable

import pytest
from fakes import FakeConnector, FakeWebSocket, VirtualClock
from s3_config import LANGUAGE_MODES
from tts_clients import CartesiaTts, SarvamTts, TtsError

TE = LANGUAGE_MODES["te-IN"]
EN = LANGUAGE_MODES["en-IN"]
HI = LANGUAGE_MODES["hi-IN"]
AUDIO_B64 = base64.b64encode(b"\x01\x02" * 80).decode("ascii")


def run(coroutine):
    return asyncio.run(coroutine)


async def until(predicate: Callable[[], bool]) -> None:
    for _ in range(2000):
        if predicate():
            return
        await asyncio.sleep(0)
    raise AssertionError("the condition never became true")


def test_sarvam_config_is_sent_before_the_text_and_flush_after() -> None:
    async def scenario() -> list[dict]:
        websocket = FakeWebSocket()
        tts = SarvamTts(FakeConnector(websocket), "k")
        await tts.prepare(TE)
        speaking = asyncio.create_task(tts.speak("నమస్కారం సార్.", TE))
        await until(lambda: {"type": "flush"} in websocket.sent)
        websocket.server_json({"type": "audio", "data": {"audio": AUDIO_B64}})
        websocket.server_json({"type": "event", "data": {"event_type": "final"}})
        await speaking
        await tts.close()
        return websocket.sent

    sent = run(scenario())
    assert sent[0]["type"] == "config"
    config = sent[0]["data"]
    assert config["model"] == "bulbul:v4-flash"
    assert config["language_code"] == "te-IN"
    assert config["speaker"] == "kavitha_te_conversation"
    assert config["speech_sample_rate"] == "8000"
    assert config["output_audio_codec"] == "linear16"
    assert sent[1] == {"type": "text", "data": {"text": "నమస్కారం సార్."}}
    assert sent[2] == {"type": "flush"}


def test_sarvam_url_header_and_no_key_in_url() -> None:
    async def scenario() -> FakeConnector:
        websocket = FakeWebSocket()
        connector = FakeConnector(websocket)
        tts = SarvamTts(connector, "secret-key")
        await tts.prepare(TE)
        await tts.close()
        return connector

    connector = run(scenario())
    assert connector.urls == [
        "wss://api.sarvam.ai/text-to-speech/ws?model=bulbul%3Av4-flash&send_completion_event=true"
    ]
    assert connector.headers == [{"Api-Subscription-Key": "secret-key"}]


def test_sarvam_first_audio_time_and_byte_count() -> None:
    async def scenario() -> tuple[float, float, int]:
        websocket = FakeWebSocket()
        clock = VirtualClock()
        tts = SarvamTts(FakeConnector(websocket), "k", clock=clock)
        await tts.prepare(TE)
        speaking = asyncio.create_task(tts.speak("hello", TE))
        await until(lambda: {"type": "flush"} in websocket.sent)
        sent_at = clock()
        clock.advance(0.2)
        websocket.server_json({"type": "audio", "data": {"audio": AUDIO_B64}})
        await until(lambda: tts._pending is not None and tts._pending.result.audio_bytes > 0)
        websocket.server_json({"type": "event", "data": {"event_type": "final"}})
        result = await speaking
        await tts.close()
        return sent_at, result.first_audio_at, result.audio_bytes

    sent_at, first_audio_at, audio_bytes = run(scenario())
    assert first_audio_at == pytest.approx(sent_at + 0.2)
    assert audio_bytes == 160


def test_sarvam_does_not_resend_config_for_the_same_voice() -> None:
    async def scenario() -> int:
        websocket = FakeWebSocket()
        tts = SarvamTts(FakeConnector(websocket), "k")
        await tts.prepare(TE)
        await tts.prepare(TE)
        await tts.prepare(TE)
        await tts.close()
        return sum(1 for message in websocket.sent if message["type"] == "config")

    assert run(scenario()) == 1


def test_sarvam_sends_new_config_when_the_voice_changes() -> None:
    async def scenario() -> list[str]:
        websocket = FakeWebSocket()
        tts = SarvamTts(FakeConnector(websocket), "k")
        await tts.prepare(TE)
        await tts.prepare(HI)
        await tts.close()
        return [message["data"]["language_code"] for message in websocket.sent if message["type"] == "config"]

    assert run(scenario()) == ["te-IN", "hi-IN"]


def test_sarvam_language_field_name_is_configurable() -> None:
    async def scenario() -> dict:
        websocket = FakeWebSocket()
        tts = SarvamTts(FakeConnector(websocket), "k", language_field="target_language_code")
        await tts.prepare(EN)
        await tts.close()
        return websocket.sent[0]["data"]

    data = run(scenario())
    assert data["target_language_code"] == "en-IN"
    assert "language_code" not in data


def test_sarvam_error_message_is_reported_and_ends_the_wait() -> None:
    async def scenario():
        websocket = FakeWebSocket()
        tts = SarvamTts(FakeConnector(websocket), "k")
        await tts.prepare(TE)
        speaking = asyncio.create_task(tts.speak("hello", TE))
        await until(lambda: {"type": "flush"} in websocket.sent)
        websocket.server_json({"type": "error", "data": {"message": "bad speaker"}})
        result = await speaking
        await tts.close()
        return result

    result = run(scenario())
    assert result.error == "bad speaker"
    assert result.first_audio_at is None


def test_a_closed_socket_is_reported_as_an_error() -> None:
    async def scenario():
        websocket = FakeWebSocket()
        tts = SarvamTts(FakeConnector(websocket), "k")
        await tts.prepare(TE)
        speaking = asyncio.create_task(tts.speak("hello", TE))
        await until(lambda: {"type": "flush"} in websocket.sent)
        websocket.server_close(1011)
        result = await speaking
        await tts.close()
        return result

    assert "1011" in run(scenario()).error


def test_reconnects_when_the_socket_has_gone_away() -> None:
    async def scenario() -> FakeConnector:
        first = FakeWebSocket()
        connector = FakeConnector(first)
        tts = SarvamTts(connector, "k")
        await tts.prepare(TE)
        first.server_close(1000)
        await until(lambda: tts._reader.done())
        second = FakeWebSocket()
        connector.websocket = second
        await tts.prepare(TE)
        await tts.close()
        return connector

    assert len(run(scenario()).urls) == 2


def test_handshake_failure_is_a_tts_error_without_the_key() -> None:
    async def scenario() -> None:
        from ws_transport import WsHandshakeError

        async def refuse(url, headers):
            raise WsHandshakeError(403, "Forbidden")

        tts = SarvamTts(refuse, "secret-key")
        await tts.prepare(TE)

    with pytest.raises(TtsError) as caught:
        run(scenario())
    assert "secret-key" not in str(caught.value)


# ---- Cartesia ---------------------------------------------------------------------------------


VOICES = {"te": "voice-te", "hi": "voice-hi", "en": "voice-en"}


def test_cartesia_message_shape_and_headers() -> None:
    async def scenario() -> tuple[list[dict], FakeConnector]:
        websocket = FakeWebSocket()
        connector = FakeConnector(websocket)
        clock = VirtualClock()
        tts = CartesiaTts(connector, "cart-key", VOICES, clock=clock)
        await tts.prepare(TE)
        speaking = asyncio.create_task(tts.speak("నమస్కారం", TE))
        await until(lambda: len(websocket.sent) == 1)
        context = websocket.sent[0]["context_id"]
        clock.advance(0.1)
        websocket.server_json({"type": "chunk", "data": AUDIO_B64, "context_id": context, "done": False})
        websocket.server_json({"type": "done", "context_id": context, "done": True})
        result = await speaking
        await tts.close()
        assert result.first_audio_at == pytest.approx(1000.1)
        return websocket.sent, connector

    sent, connector = run(scenario())
    message = sent[0]
    assert message["model_id"] == "sonic-3.6-2026-08-27"
    assert message["voice"] == {"mode": "id", "id": "voice-te"}
    assert message["language"] == "te"
    assert message["continue"] is False
    assert message["max_buffer_delay_ms"] == 0
    assert message["output_format"] == {"container": "raw", "encoding": "pcm_s16le", "sample_rate": 8000}
    assert connector.urls == ["wss://api.cartesia.ai/tts/websocket"]
    assert connector.headers == [{"X-API-Key": "cart-key", "Cartesia-Version": "2026-08-14"}]


def test_cartesia_word_timestamps_and_audio_are_collected_when_asked() -> None:
    async def scenario():
        websocket = FakeWebSocket()
        tts = CartesiaTts(FakeConnector(websocket), "k", VOICES, collect_audio=True, add_timestamps=True)
        await tts.prepare(TE)
        speaking = asyncio.create_task(tts.speak("hello world", TE))
        await until(lambda: len(websocket.sent) == 1)
        assert websocket.sent[0]["add_timestamps"] is True
        context = websocket.sent[0]["context_id"]
        websocket.server_json({"type": "chunk", "data": AUDIO_B64, "context_id": context})
        websocket.server_json(
            {
                "type": "timestamps",
                "context_id": context,
                "word_timestamps": {"words": ["hello", "world"], "start": [0.0, 0.5], "end": [0.4, 0.9]},
            }
        )
        websocket.server_json({"type": "done", "context_id": context})
        result = await speaking
        await tts.close()
        return result

    result = run(scenario())
    assert result.word_timings == [("hello", 0.0, 0.4), ("world", 0.5, 0.9)]
    assert bytes(result.audio) == base64.b64decode(AUDIO_B64)


def test_audio_is_not_kept_unless_asked() -> None:
    async def scenario():
        websocket = FakeWebSocket()
        tts = CartesiaTts(FakeConnector(websocket), "k", VOICES)
        await tts.prepare(TE)
        speaking = asyncio.create_task(tts.speak("hello", TE))
        await until(lambda: len(websocket.sent) == 1)
        assert websocket.sent[0]["add_timestamps"] is False
        context = websocket.sent[0]["context_id"]
        websocket.server_json({"type": "chunk", "data": AUDIO_B64, "context_id": context})
        websocket.server_json({"type": "done", "context_id": context})
        result = await speaking
        await tts.close()
        return result

    result = run(scenario())
    assert result.audio is None
    assert result.audio_bytes == 160


def test_sarvam_collects_audio_when_asked() -> None:
    async def scenario():
        websocket = FakeWebSocket()
        tts = SarvamTts(FakeConnector(websocket), "k", collect_audio=True)
        await tts.prepare(TE)
        speaking = asyncio.create_task(tts.speak("hello", TE))
        await until(lambda: {"type": "flush"} in websocket.sent)
        websocket.server_json({"type": "audio", "data": {"audio": AUDIO_B64}})
        websocket.server_json({"type": "event", "data": {"event_type": "final"}})
        result = await speaking
        await tts.close()
        return result

    assert bytes(run(scenario()).audio) == base64.b64decode(AUDIO_B64)


def test_cartesia_ignores_another_context() -> None:
    async def scenario():
        websocket = FakeWebSocket()
        tts = CartesiaTts(FakeConnector(websocket), "k", VOICES)
        await tts.prepare(TE)
        speaking = asyncio.create_task(tts.speak("hello", TE))
        await until(lambda: len(websocket.sent) == 1)
        context = websocket.sent[0]["context_id"]
        websocket.server_json({"type": "chunk", "data": AUDIO_B64, "context_id": "someone-else"})
        await asyncio.sleep(0)
        assert tts._pending.result.first_audio_at is None
        websocket.server_json({"type": "chunk", "data": AUDIO_B64, "context_id": context})
        websocket.server_json({"type": "done", "context_id": context})
        result = await speaking
        await tts.close()
        return result

    assert run(scenario()).audio_bytes == 160


def test_cartesia_error_is_reported() -> None:
    async def scenario():
        websocket = FakeWebSocket()
        tts = CartesiaTts(FakeConnector(websocket), "k", VOICES)
        await tts.prepare(TE)
        speaking = asyncio.create_task(tts.speak("hello", TE))
        await until(lambda: len(websocket.sent) == 1)
        context = websocket.sent[0]["context_id"]
        websocket.server_json(
            {"type": "error", "context_id": context, "error_code": "bad_voice", "message": "no such voice"}
        )
        result = await speaking
        await tts.close()
        return result

    assert run(scenario()).error == "bad_voice: no such voice"


def test_cartesia_prepare_refuses_a_language_without_a_voice() -> None:
    async def scenario() -> None:
        websocket = FakeWebSocket()
        tts = CartesiaTts(FakeConnector(websocket), "k", {"en": "voice-en"})
        try:
            await tts.prepare(TE)
        finally:
            await tts.close()

    with pytest.raises(TtsError):
        run(scenario())
