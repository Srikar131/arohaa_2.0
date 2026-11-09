"""The Sarvam ASR clients against scripted sockets: connection shape, chunking, finals, errors and billing."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

import pytest
from fakes import FakeConnector, FakeWebSocket, VirtualClock
from s3_config import LANGUAGE_MODES
from sarvam_asr import AsrError, AsrNotEnabled, SarvamGaAsr, SarvamRealtimeAsr
from ws_transport import WsHandshakeError

TE = LANGUAGE_MODES["te-IN"]
FRAME = b"\x01\x02" * 160


def run(coroutine):
    return asyncio.run(coroutine)


async def until(predicate: Callable[[], bool]) -> None:
    for _ in range(2000):
        if predicate():
            return
        await asyncio.sleep(0)
    raise AssertionError("the condition never became true")


async def open_realtime(websocket: FakeWebSocket, **overrides) -> tuple[SarvamRealtimeAsr, FakeConnector]:
    connector = FakeConnector(websocket)
    kwargs = {
        "model": "saaras:v3-realtime",
        "language_code": TE.language_code,
        "asr_mode": TE.asr_mode,
        "chunk_ms": 20,
    }
    kwargs.update(overrides)
    asr = SarvamRealtimeAsr(connector, "secret-key", **kwargs)
    websocket.server_json({"event": "session.begin", "config": {"model": kwargs["model"]}})
    await asr.open()
    return asr, connector


def query_of(url: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(url).query)


def test_realtime_connection_url_and_header() -> None:
    async def scenario() -> FakeConnector:
        websocket = FakeWebSocket()
        asr, connector = await open_realtime(websocket, model="saaras:v4")
        await asr._shutdown()
        return connector

    connector = run(scenario())
    url = connector.urls[0]
    assert url.startswith("wss://api.sarvam.ai/speech-to-text-realtime/ws?")
    query = query_of(url)
    assert query["endpointing"] == ["manual"]
    assert query["model"] == ["saaras:v4"]
    assert query["language_code"] == ["te-IN"]
    assert query["stream_type"] == ["fast"]
    assert query["encoding"] == ["linear16"]
    assert query["sample_rate"] == ["8000"]
    assert query["mode"] == ["transcribe"]
    assert connector.headers == [{"API-SUBSCRIPTION-KEY": "secret-key"}]


def test_the_key_is_never_in_the_url() -> None:
    async def scenario() -> str:
        websocket = FakeWebSocket()
        asr, connector = await open_realtime(websocket)
        await asr._shutdown()
        return connector.urls[0]

    assert "secret-key" not in run(scenario())


def test_20_ms_chunks_are_sent_as_they_arrive() -> None:
    async def scenario() -> list[dict]:
        websocket = FakeWebSocket()
        asr, _ = await open_realtime(websocket, chunk_ms=20)
        await asr.speech_start()
        await asr.send_audio(FRAME)
        await asr._shutdown()
        return websocket.sent

    sent = run(scenario())
    assert sent[0] == {"event": "speech_start"}
    assert sent[1]["event"] == "audio_input"
    assert base64.b64decode(sent[1]["audio"]) == FRAME


def test_50_ms_chunks_buffer_until_a_full_chunk_is_ready() -> None:
    async def scenario() -> list[dict]:
        websocket = FakeWebSocket()
        asr, _ = await open_realtime(websocket, chunk_ms=50)
        for _ in range(5):
            await asr.send_audio(FRAME)
        await asr._shutdown()
        return websocket.sent

    sent = run(scenario())
    # 5 frames of 320 bytes is 1,600 bytes: exactly two 800-byte chunks of 50 ms.
    assert [len(base64.b64decode(item["audio"])) for item in sent] == [800, 800]


def test_speech_end_flushes_buffered_audio_before_the_boundary() -> None:
    async def scenario() -> list[dict]:
        websocket = FakeWebSocket()
        asr, _ = await open_realtime(websocket, chunk_ms=50)
        await asr.send_audio(FRAME)
        await asr.speech_end()
        await asr._shutdown()
        return websocket.sent

    sent = run(scenario())
    assert sent[0]["event"] == "audio_input"
    assert len(base64.b64decode(sent[0]["audio"])) == len(FRAME)
    assert sent[1] == {"event": "speech_end"}


def test_final_transcript_arrives_with_the_clock_reading() -> None:
    async def scenario() -> tuple[str, float, int]:
        websocket = FakeWebSocket()
        clock = VirtualClock()
        asr, _ = await open_realtime(websocket, clock=clock)
        websocket.server_json({"event": "transcript.partial", "text": "నమస్"})
        clock.advance(0.05)
        await until(lambda: asr.partial_count == 1)
        clock.advance(0.1)
        websocket.server_json({"event": "transcript.final", "utterance_idx": 0, "text": "నమస్కారం"})
        final = await asr.wait_final(timeout_s=1.0)
        await asr._shutdown()
        return final.text, final.arrival, asr.partial_count

    text, arrival, partials = run(scenario())
    assert text == "నమస్కారం"
    assert arrival == pytest.approx(1000.15)
    assert partials == 1


def test_close_returns_the_billed_seconds_from_session_end() -> None:
    async def scenario() -> tuple[float | None, list[dict]]:
        websocket = FakeWebSocket()
        asr, _ = await open_realtime(websocket)

        async def reply() -> None:
            await until(lambda: {"event": "end"} in websocket.sent)
            websocket.server_json({"event": "session.end", "audio_duration_s": "3.4"})

        task = asyncio.create_task(reply())
        billed = await asr.close()
        await task
        return billed, websocket.sent

    billed, sent = run(scenario())
    assert billed == pytest.approx(3.4)
    assert sent[-1] == {"event": "end"}


def test_close_without_session_end_returns_none() -> None:
    async def scenario() -> float | None:
        websocket = FakeWebSocket()
        asr, _ = await open_realtime(websocket)

        async def close_server() -> None:
            await until(lambda: {"event": "end"} in websocket.sent)
            websocket.server_close(1000)

        task = asyncio.create_task(close_server())
        billed = await asr.close()
        await task
        return billed

    assert run(scenario()) is None


def test_close_code_4000_during_open_means_not_enabled() -> None:
    async def scenario() -> None:
        websocket = FakeWebSocket()
        websocket.server_close(4000)
        connector = FakeConnector(websocket)
        asr = SarvamRealtimeAsr(
            connector, "k", model="saaras:v4", language_code="te-IN", asr_mode="transcribe", chunk_ms=20
        )
        await asr.open()

    with pytest.raises(AsrNotEnabled):
        run(scenario())


def test_a_failed_open_closes_the_socket() -> None:
    websocket = FakeWebSocket()

    async def scenario() -> None:
        websocket.server_json(
            {
                "event": "error",
                "code": "rate_limit_exceeded",
                "message": "Rate limit exceeded.",
                "is_fatal": True,
            }
        )
        asr = SarvamRealtimeAsr(
            FakeConnector(websocket),
            "k",
            model="saaras:v4",
            language_code="te-IN",
            asr_mode="transcribe",
            chunk_ms=20,
        )
        await asr.open()

    with pytest.raises(AsrError, match="rate_limit_exceeded"):
        run(scenario())
    assert websocket.closed


@pytest.mark.parametrize(
    ("status", "expected"),
    [(401, AsrNotEnabled), (403, AsrNotEnabled), (404, AsrNotEnabled), (500, AsrError), (None, AsrError)],
)
def test_handshake_refusals_are_classified(status: int | None, expected: type[AsrError]) -> None:
    async def scenario() -> None:
        async def refuse(url, headers):
            raise WsHandshakeError(status, "refused")

        asr = SarvamRealtimeAsr(
            refuse, "k", model="saaras:v4", language_code="te-IN", asr_mode="transcribe", chunk_ms=20
        )
        await asr.open()

    with pytest.raises(expected) as caught:
        run(scenario())
    assert "k" not in str(caught.value).split()


def test_fatal_server_error_fails_the_wait_for_final() -> None:
    async def scenario() -> None:
        websocket = FakeWebSocket()
        asr, _ = await open_realtime(websocket)
        websocket.server_json(
            {"event": "error", "code": "quota_exceeded", "is_fatal": True, "message": "out of quota"}
        )
        await asr.wait_final(timeout_s=1.0)

    with pytest.raises(AsrError, match="out of quota"):
        run(scenario())


def test_non_fatal_server_error_is_recorded_and_ignored() -> None:
    async def scenario() -> list[str]:
        websocket = FakeWebSocket()
        asr, _ = await open_realtime(websocket)
        websocket.server_json(
            {"event": "error", "code": "invalid_config", "is_fatal": False, "message": "nope"}
        )
        websocket.server_json({"event": "transcript.final", "text": "ok"})
        await asr.wait_final(timeout_s=1.0)
        await asr._shutdown()
        return asr.server_errors

    assert run(scenario()) == ["invalid_config: nope"]


def test_wait_for_final_times_out() -> None:
    async def scenario() -> None:
        websocket = FakeWebSocket()
        asr, _ = await open_realtime(websocket)
        await asr.wait_final(timeout_s=0.01)

    with pytest.raises(AsrError, match="timed out"):
        run(scenario())


def test_connection_closing_mid_turn_fails_the_wait_for_final() -> None:
    async def scenario() -> None:
        websocket = FakeWebSocket()
        asr, _ = await open_realtime(websocket)
        websocket.server_close(1011)
        await asr.wait_final(timeout_s=1.0)

    with pytest.raises(AsrError, match="1011"):
        run(scenario())


# ---- the GA fallback socket -------------------------------------------------------------------


def test_ga_socket_shapes() -> None:
    async def scenario() -> tuple[FakeWebSocket, FakeConnector, float | None]:
        websocket = FakeWebSocket()
        connector = FakeConnector(websocket)
        asr = SarvamGaAsr(
            connector, "k", model="saaras:v4", language_code="hi-IN", asr_mode="codemix", chunk_ms=20
        )
        await asr.open()
        await asr.speech_start()
        await asr.send_audio(FRAME)
        await asr.speech_end()
        websocket.server_json(
            {"type": "data", "data": {"transcript": "नमस्ते", "metrics": {"audio_duration": 2.5}}}
        )
        final = await asr.wait_final(timeout_s=1.0)
        assert final.text == "नमस्ते"
        billed = await asr.close()
        return websocket, connector, billed

    websocket, connector, billed = run(scenario())
    url = connector.urls[0]
    assert url.startswith("wss://api.sarvam.ai/speech-to-text/ws?")
    query = query_of(url)
    assert query["language-code"] == ["hi-IN"]
    assert query["mode"] == ["codemix"]
    assert query["sample_rate"] == ["8000"]
    assert query["input_audio_codec"] == ["pcm_s16le"]
    assert connector.headers == [{"Api-Subscription-Key": "k"}]
    audio = websocket.sent[0]["audio"]
    assert audio["sample_rate"] == "8000"
    assert base64.b64decode(audio["data"]) == FRAME
    assert websocket.sent[1] == {"type": "flush"}
    assert billed == pytest.approx(2.5)


def test_ga_server_error_fails_the_wait() -> None:
    async def scenario() -> None:
        websocket = FakeWebSocket()
        connector = FakeConnector(websocket)
        asr = SarvamGaAsr(
            connector, "k", model="saaras:v4", language_code="hi-IN", asr_mode="transcribe", chunk_ms=20
        )
        await asr.open()
        websocket.server_json({"type": "error", "data": {"code": "BAD", "error": "bad audio"}})
        await asr.wait_final(timeout_s=1.0)

    with pytest.raises(AsrError, match="bad audio"):
        run(scenario())
