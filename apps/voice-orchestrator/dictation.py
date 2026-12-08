"""Writes down what the founder says into the Voice Lab's microphone, while they say it.

The page publishes its microphone to a LiveKit room of its own. This joins that room, sends the
sound to Sarvam's realtime speech-to-text in code-mix mode (Telugu and Hindi in their own scripts,
English words in English letters), and sends the words back on the room's data channel, topic
"dictation":

* ``{"type": "ready"}`` once speech-to-text is listening;
* ``{"type": "partial", "text": ...}`` for the sentence under way, as its words firm up;
* ``{"type": "final", "text": ...}`` for each finished sentence;
* ``{"type": "done", "text": ...}`` with everything, after the last sentence is finished;
* ``{"type": "error", "text": ...}`` when listening cannot go on.

A ``{"type": "stop"}`` message from the page, the page leaving, or the time limit ends it. Nothing is
stored: the words exist only on the page.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from dataclasses import dataclass
from typing import Any, Final

from livekit import rtc

from arohha_contracts.providers import (
    AsrFinalTranscript,
    AsrPartialTranscript,
    AsrSessionClosed,
    AsrSessionConfig,
    ProviderError,
    StreamingAsrProvider,
    StreamingAsrSession,
)

logger = logging.getLogger("dictation")

SCRIBE_IDENTITY: Final = "arohha-scribe"
TOPIC: Final = "dictation"
SAMPLE_RATE: Final = 16000
_FRAME_MS: Final = 20
_SPEAKER_WAIT_S: Final = 30.0
# After "stop", how long the last sentence has to come back.
_FINISH_WAIT_S: Final = 4.0


@dataclass(frozen=True, slots=True)
class DictationSettings:
    livekit_url: str
    token: str
    room_name: str
    asr_model: str
    # A BCP-47 code, or "auto" to let speech-to-text tell the language sentence by sentence.
    language: str = "auto"
    max_seconds: int = 600
    # A thinking pause in a brief is longer than one between call turns.
    silence_ms: int = 900


class DictationSession:
    """One founder's microphone, written down, until they stop."""

    def __init__(self, settings: DictationSettings, asr_provider: StreamingAsrProvider) -> None:
        self._settings = settings
        self._asr_provider = asr_provider
        self._room = rtc.Room()
        self._speaker: asyncio.Future[rtc.Track] = asyncio.get_running_loop().create_future()
        self._stop = asyncio.Event()
        self._finals: list[str] = []
        self._pending = ""
        self._finished = asyncio.Event()

    def _on_track(self, track: rtc.Track, *_: Any) -> None:
        if track.kind == rtc.TrackKind.KIND_AUDIO and not self._speaker.done():
            self._speaker.set_result(track)

    def _on_data(self, packet: rtc.DataPacket) -> None:
        if packet.topic != TOPIC:
            return
        with contextlib.suppress(ValueError, UnicodeDecodeError):
            message = json.loads(bytes(packet.data).decode())
            if isinstance(message, dict) and message.get("type") == "stop":
                self._stop.set()

    async def _send(self, payload: dict[str, Any]) -> None:
        with contextlib.suppress(Exception):
            await self._room.local_participant.publish_data(
                json.dumps(payload, ensure_ascii=False).encode(), reliable=True, topic=TOPIC
            )

    async def run(self) -> None:
        room = self._room
        room.on("track_subscribed", self._on_track)
        room.on("data_received", self._on_data)
        room.on("participant_disconnected", lambda *_: self._stop.set())
        room.on("disconnected", lambda *_: self._stop.set())
        asr: StreamingAsrSession | None = None
        tasks: list[asyncio.Task[None]] = []
        try:
            await room.connect(self._settings.livekit_url, self._settings.token)
            asr = await self._asr_provider.open_session(
                AsrSessionConfig(
                    model=self._settings.asr_model,
                    language_code=self._settings.language,
                    sample_rate_hz=SAMPLE_RATE,
                    stream_type="fast",
                    endpointing="vad",
                    silence_duration_ms=self._settings.silence_ms,
                    mode="codemix",
                )
            )
            speaker = await asyncio.wait_for(self._speaker, _SPEAKER_WAIT_S)
            # Said once the page is surely in the room, so it is not lost before the page joins.
            await self._send({"type": "ready"})
            tasks = [
                asyncio.create_task(self._pump(speaker, asr)),
                asyncio.create_task(self._read(asr)),
            ]
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), self._settings.max_seconds)
            tasks[0].cancel()
            await self._finish(asr)
            await self._send({"type": "done", "text": " ".join(self._finals)})
        except TimeoutError:
            await self._send({"type": "error", "text": "No microphone reached the server. Try again."})
        except ProviderError as error:
            logger.warning("dictation in %s stopped: %s", self._settings.room_name, error)
            await self._send(
                {"type": "error", "text": "Speech-to-text could not start. Try again in a minute."}
            )
        except Exception:
            logger.exception("dictation in %s failed", self._settings.room_name)
            await self._send({"type": "error", "text": "Listening stopped because of a server error."})
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if asr is not None:
                with contextlib.suppress(Exception):
                    await asr.aclose()
            with contextlib.suppress(Exception):
                await room.disconnect()

    async def _finish(self, asr: StreamingAsrSession) -> None:
        """Have the sentence under way written down before saying "done"."""
        self._finished.clear()
        if not self._pending:
            return
        with contextlib.suppress(ProviderError):
            await asr.flush()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._finished.wait(), _FINISH_WAIT_S)
        if self._pending:
            # Speech-to-text did not finish it in time: keep the words it had.
            self._finals.append(self._pending)
            await self._send({"type": "final", "text": self._pending})
            self._pending = ""

    async def _pump(self, track: rtc.Track, asr: StreamingAsrSession) -> None:
        stream = rtc.AudioStream(track, sample_rate=SAMPLE_RATE, num_channels=1, frame_size_ms=_FRAME_MS)
        try:
            async for event in stream:
                with contextlib.suppress(ProviderError):
                    await asr.send_audio(event.frame.data.tobytes())
        finally:
            await stream.aclose()

    async def _read(self, asr: StreamingAsrSession) -> None:
        async for event in asr.events():
            if isinstance(event, AsrPartialTranscript):
                self._pending = event.text.strip()
                if self._pending:
                    await self._send({"type": "partial", "text": self._pending})
            elif isinstance(event, AsrFinalTranscript):
                text = event.text.strip()
                self._pending = ""
                if text:
                    self._finals.append(text)
                    await self._send({"type": "final", "text": text})
                self._finished.set()
            elif isinstance(event, AsrSessionClosed):
                if not self._stop.is_set():
                    logger.warning(
                        "speech-to-text closed dictation %s: %s %s",
                        self._settings.room_name,
                        event.close_code,
                        event.reason,
                    )
                    await self._send(
                        {"type": "error", "text": "Speech-to-text stopped listening. Start again."}
                    )
                self._finished.set()
                self._stop.set()
                return
