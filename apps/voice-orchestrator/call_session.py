"""One call: the worker joins a LiveKit room, listens to the caller and speaks checked answers.

Audio path: caller microphone, Sarvam speech-to-text (which also decides when the caller has
finished), the turn logic in ``voice_loop``, Sarvam text-to-speech, the room. Everything is
streamed: a sentence goes to the voice as soon as it has been checked, while the model is still
writing the next one.

What this row leaves to later rows:

* The worker does not listen while it speaks, so the caller cannot interrupt it (row 6).
* Turn ends come from Sarvam's own silence window, not the Indic rules of FR-21 (row 6).
* A speech vendor failure ends the call. Forwarding to a person needs the phone leg (row 2).
* No call row, consent row or pulse reservation is written (rows 5 and 8, and billing).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Final

from livekit import rtc
from pipeline.answer_templates import LANGUAGES
from voice_loop import TenantFacts, TurnTrace, VoiceLoop

from arohha_contracts.providers import (
    SARVAM_TTS_MODEL,
    AsrConfigUpdate,
    AsrFinalTranscript,
    AsrSessionClosed,
    AsrSessionConfig,
    AsrSpeechStarted,
    LlmStreamingProvider,
    ProviderError,
    ProviderUnavailableError,
    StreamingAsrProvider,
    StreamingAsrSession,
    StreamingTtsProvider,
    StreamingTtsSession,
    TtsAudioChunk,
    TtsSessionClosed,
    TtsSessionConfig,
    TtsUtteranceDone,
)

logger = logging.getLogger("call")

AGENT_IDENTITY: Final = "arohha-agent"
ASR_MODEL: Final = "saaras:v3-realtime"
ASR_SAMPLE_RATE: Final = 16000
TTS_SAMPLE_RATE: Final = 24000
# One voice per language, the ones the Phase 0 measurements used (engineering/measurements.md).
VOICES: Final = {
    "te-IN": "kavitha_te_conversation",
    "hi-IN": "simran_hi_conversation",
    "en-IN": "simran_en_conversation",
}
_FRAME_MS: Final = 20
_TTS_FRAME_BYTES: Final = TTS_SAMPLE_RATE * 2 * _FRAME_MS // 1000
_CALLER_WAIT_S: Final = 60.0
_TTS_FIRST_AUDIO_TIMEOUT_S: Final = 10.0
_TTS_PING_S: Final = 25.0
_ASR_REOPEN_LIMIT: Final = 3
# A microphone frame louder than this counts as the caller speaking, for timing only.
_LOUD_PEAK: Final = 1200
# After the agent's last audio has played, wait this long before listening again, so the tail
# of its own voice coming back through the caller's speaker is not heard as a new turn.
_LISTEN_AGAIN_DELAY_S: Final = 0.25


@dataclass(frozen=True)
class CallSettings:
    livekit_url: str
    token: str
    room_name: str
    model: str
    max_seconds: float


@dataclass
class _Heard:
    text: str
    language: str
    speech_ended_at: float | None
    final_at: float
    last_loud_at: float | None


def _spoken_language(reported: str | None, text: str, fallback: str) -> str:
    """The language to answer in: the script the caller's words came back in.

    Sarvam's detected language is not used when the script says otherwise: it stays on the
    first language it heard, so a caller who switched would keep getting the old one. Telugu or
    Hindi with English words mixed in still counts as Telugu or Hindi.
    """
    telugu = sum("ఀ" <= character <= "౿" for character in text)
    hindi = sum("ऀ" <= character <= "ॿ" for character in text)
    if telugu or hindi:
        return "te-IN" if telugu >= hindi else "hi-IN"
    if reported in LANGUAGES and reported != "en-IN":
        # Words in English letters only, in a call Sarvam hears as Telugu or Hindi.
        return str(reported)
    if text.isascii():
        return "en-IN"
    return fallback


def _ms(later: float | None, earlier: float | None) -> int | None:
    if later is None or earlier is None:
        return None
    return round((later - earlier) * 1000)


class CallSession:
    """Runs one call from joining the room to leaving it."""

    def __init__(
        self,
        settings: CallSettings,
        facts: TenantFacts,
        llm: LlmStreamingProvider,
        asr: StreamingAsrProvider,
        tts: StreamingTtsProvider,
    ) -> None:
        self._settings = settings
        self._facts = facts
        self._asr_provider = asr
        self._tts_provider = tts
        self._loop = VoiceLoop(facts, llm, settings.model)
        self._room = rtc.Room()
        self._source = rtc.AudioSource(TTS_SAMPLE_RATE, 1, queue_size_ms=2000)
        self._asr: StreamingAsrSession | None = None
        self._tts: dict[str, StreamingTtsSession] = {}
        self._heard: asyncio.Queue[_Heard] = asyncio.Queue()
        self._caller_track: asyncio.Future[rtc.Track] = asyncio.get_running_loop().create_future()
        self._ended = asyncio.Event()
        self._end_reason = "caller left"
        self._speaking = False
        self._audio_started = False
        self._first_audio_at: float | None = None
        self._last_loud_at: float | None = None
        self._language = facts.primary_language if facts.primary_language in LANGUAGES else "en-IN"
        self._turns = 0
        self._tts_characters = 0
        self._started_at = time.perf_counter()

    # -- room -----------------------------------------------------------------

    def _on_track(self, track: rtc.Track, *_: Any) -> None:
        if track.kind == rtc.TrackKind.KIND_AUDIO and not self._caller_track.done():
            self._caller_track.set_result(track)

    def _end(self, reason: str) -> None:
        if not self._ended.is_set():
            self._end_reason = reason
            self._ended.set()

    async def run(self) -> None:
        room = self._room
        room.on("track_subscribed", self._on_track)
        room.on("participant_disconnected", lambda *_: self._end("caller left"))
        room.on("disconnected", lambda *_: self._end("room closed"))
        tasks: list[asyncio.Task[None]] = []
        try:
            await room.connect(self._settings.livekit_url, self._settings.token)
            track = rtc.LocalAudioTrack.create_audio_track("agent-voice", self._source)
            await room.local_participant.publish_track(
                track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
            )
            # Open the vendor sockets while the caller is still connecting.
            self._asr = await self._open_asr()
            await self._tts_session(self._language)
            caller = await asyncio.wait_for(self._caller_track, _CALLER_WAIT_S)
            tasks = [
                asyncio.create_task(self._pump_microphone(caller)),
                asyncio.create_task(self._read_transcripts()),
                asyncio.create_task(self._take_turns()),
                asyncio.create_task(self._keep_voices_open()),
            ]
            await self._greet()
            ended = asyncio.create_task(self._ended.wait())
            done, _ = await asyncio.wait(
                [ended, *tasks], timeout=self._settings.max_seconds, return_when=asyncio.FIRST_COMPLETED
            )
            ended.cancel()
            if not done:
                self._end("the call reached its time limit")
            for task in done:
                if task is not ended and task.exception() is not None:
                    self._end(f"{type(task.exception()).__name__}: {task.exception()}")
        except TimeoutError:
            self._end("no caller audio arrived")
        except ProviderError as error:
            self._end(f"{type(error).__name__}: {error}")
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            billed = None
            if self._asr is not None:
                await self._asr.aclose()
                billed = getattr(self._asr, "billed_audio_seconds", None)
            for session in self._tts.values():
                self._tts_characters += getattr(session, "characters_sent", 0)
                await session.aclose()
            with contextlib.suppress(Exception):
                await room.disconnect()
            await self._source.aclose()
            self._log(
                "call_ended",
                reason=self._end_reason,
                seconds=round(time.perf_counter() - self._started_at, 1),
                turns=self._turns,
                asr_billed_seconds=billed,
                tts_characters=self._tts_characters,
            )

    def _log(self, event: str, **fields: Any) -> None:
        record = {"event": event, "room": self._settings.room_name, "tenant": self._facts.slug, **fields}
        logger.info(json.dumps(record, ensure_ascii=False))

    async def _show(self, speaker: str, text: str, **fields: Any) -> None:
        """Send a line of the transcript to the caller's page. The call does not depend on it."""
        payload = json.dumps({"speaker": speaker, "text": text, **fields}, ensure_ascii=False)
        with contextlib.suppress(Exception):
            await self._room.local_participant.publish_data(
                payload.encode(), reliable=True, topic="transcript"
            )

    # -- listening ------------------------------------------------------------

    async def _open_asr(self) -> StreamingAsrSession:
        return await self._asr_provider.open_session(
            AsrSessionConfig(
                model=ASR_MODEL,
                language_code="auto",
                sample_rate_hz=ASR_SAMPLE_RATE,
                stream_type="fast",
                endpointing="vad",
                silence_duration_ms=500,
                # English words stay in English letters, which is how the fact list spells them.
                mode="codemix",
            )
        )

    async def _pump_microphone(self, track: rtc.Track) -> None:
        stream = rtc.AudioStream(track, sample_rate=ASR_SAMPLE_RATE, num_channels=1, frame_size_ms=_FRAME_MS)
        try:
            async for event in stream:
                pcm = event.frame.data.tobytes()
                if self._speaking:
                    # Silence keeps Sarvam's clock running without hearing the agent's own voice.
                    pcm = bytes(len(pcm))
                else:
                    samples = memoryview(pcm).cast("h")
                    if max(max(samples), -min(samples)) >= _LOUD_PEAK:
                        self._last_loud_at = time.perf_counter()
                asr = self._asr
                if asr is None:
                    continue
                with contextlib.suppress(ProviderError):
                    await asr.send_audio(pcm)
        finally:
            await stream.aclose()

    async def _read_transcripts(self) -> None:
        reopened = 0
        while True:
            asr = self._asr
            assert asr is not None
            async for event in asr.events():
                if isinstance(event, AsrSpeechStarted):
                    self._log("caller_speech_started", utterance=event.utterance_id)
                elif isinstance(event, AsrFinalTranscript) and event.text.strip():
                    self._language = _spoken_language(event.language, event.text, self._language)
                    self._heard.put_nowait(
                        _Heard(
                            event.text.strip(),
                            self._language,
                            getattr(asr, "speech_ended_at", None),
                            getattr(asr, "final_arrived_at", None) or time.perf_counter(),
                            self._last_loud_at,
                        )
                    )
                    self._log("heard", text=event.text.strip(), sarvam_language=event.language)
                    # Detect the language afresh for the next thing the caller says.
                    with contextlib.suppress(ProviderError):
                        await asr.update_config(AsrConfigUpdate(language_code="auto"))
                elif isinstance(event, AsrSessionClosed):
                    self._log("asr_closed", code=event.close_code, reason=event.reason)
            # The socket ended while the call is still on: open another, a few times at most.
            reopened += 1
            if reopened > _ASR_REOPEN_LIMIT:
                raise ProviderUnavailableError("Sarvam speech-to-text kept closing the session")
            self._asr = None
            await asr.aclose()
            self._asr = await self._open_asr()

    # -- answering ------------------------------------------------------------

    async def _take_turns(self) -> None:
        """Answer each thing the caller says. If they go on before the answer starts, start over."""
        while True:
            heard = await self._heard.get()
            while True:
                self._audio_started = False
                turn = asyncio.create_task(self._answer(heard))
                more = asyncio.create_task(self._heard.get())
                await asyncio.wait([turn, more], return_when=asyncio.FIRST_COMPLETED)
                if more.done() and not turn.done() and not self._audio_started:
                    turn.cancel()
                    await asyncio.gather(turn, return_exceptions=True)
                    extra = more.result()
                    heard = _Heard(
                        f"{heard.text} {extra.text}",
                        extra.language,
                        extra.speech_ended_at,
                        extra.final_at,
                        extra.last_loud_at,
                    )
                    self._log("turn_restarted", transcript=heard.text)
                    continue
                try:
                    await turn
                finally:
                    if not more.done():
                        more.cancel()
                        await asyncio.gather(more, return_exceptions=True)
                if more.cancelled():
                    break
                heard = more.result()

    async def _answer(self, heard: _Heard) -> None:
        self._turns += 1
        self._first_audio_at = None
        trace = TurnTrace()
        await self._show("caller", heard.text, language=heard.language)
        kinds: list[str] = []
        try:
            async for part in self._loop.answer(heard.text, heard.language, trace):
                kinds.append(part.template or part.kind)
                for clause in part.clauses:
                    trace.spoken.append(clause)
                    await self._say(clause, heard.language)
                    await self._show("agent", clause, kind=part.kind)
        finally:
            await self._finish_speaking()
        usage = trace.usage
        self._log(
            "turn",
            turn=self._turns,
            language=heard.language,
            transcript=heard.text,
            model_output=trace.model_output.strip(),
            spoken=trace.spoken,
            kinds=kinds,
            escalated=trace.escalated,
            reasons=trace.reasons,
            llm_error=trace.llm_error,
            ms={
                "speech_end_to_transcript": _ms(heard.final_at, heard.speech_ended_at),
                "transcript_to_llm_first_text": _ms(trace.llm_first_text_at, heard.final_at),
                "transcript_to_first_checked": _ms(trace.first_checked_at, heard.final_at),
                "transcript_to_first_audio": _ms(self._first_audio_at, heard.final_at),
                "speech_end_to_first_audio": _ms(self._first_audio_at, heard.speech_ended_at),
                "last_loud_frame_to_first_audio": _ms(self._first_audio_at, heard.last_loud_at),
            },
            tokens=None
            if usage is None
            else {
                "prompt": usage.prompt_token_count,
                "cached": usage.cached_content_token_count,
                "output": usage.candidates_token_count,
            },
        )

    async def _greet(self) -> None:
        text, language = self._facts.greeting()
        try:
            await self._say(text, language)
            await self._show("agent", text, kind="GREETING")
        finally:
            await self._finish_speaking()
        self._log("greeted", language=language, text=text)

    # -- speaking -------------------------------------------------------------

    async def _tts_session(self, language: str) -> StreamingTtsSession:
        session = self._tts.get(language)
        if session is not None and not getattr(session, "closed", False):
            return session
        if session is not None:
            self._tts_characters += getattr(session, "characters_sent", 0)
            await session.aclose()
        session = await self._tts_provider.open_session(
            TtsSessionConfig(
                model=SARVAM_TTS_MODEL,
                language_code=language,
                speaker=VOICES[language],
                sample_rate_hz=TTS_SAMPLE_RATE,
                codec="linear16",
            )
        )
        self._tts[language] = session
        return session

    async def _keep_voices_open(self) -> None:
        """Sarvam closes an idle voice socket after a minute."""
        while True:
            await asyncio.sleep(_TTS_PING_S)
            for session in list(self._tts.values()):
                with contextlib.suppress(ProviderError):
                    await session.ping()

    async def _say(self, text: str, language: str) -> None:
        """Synthesize one sentence and play it into the room as the audio arrives.

        The voice follows the script of the sentence itself, not the language the caller was
        heard in: an English voice reading Telugu sounds wrong and changes the voice mid-call.
        """
        language = _spoken_language(None, text, language)
        session = await self._tts_session(language)
        await session.send_text(text)
        await session.flush()
        leftover = b""
        events = session.events()
        try:
            while True:
                timeout = _TTS_FIRST_AUDIO_TIMEOUT_S if not leftover and not self._speaking else 15.0
                event = await asyncio.wait_for(anext(events), timeout)
                if isinstance(event, TtsAudioChunk):
                    if self._first_audio_at is None:
                        self._first_audio_at = time.perf_counter()
                    self._speaking = True
                    self._audio_started = True
                    audio = leftover + event.audio
                    usable = len(audio) - len(audio) % _TTS_FRAME_BYTES
                    leftover = audio[usable:]
                    for start in range(0, usable, _TTS_FRAME_BYTES):
                        await self._play(audio[start : start + _TTS_FRAME_BYTES])
                elif isinstance(event, TtsUtteranceDone):
                    break
                elif isinstance(event, TtsSessionClosed):
                    self._tts.pop(language, None)
                    raise ProviderUnavailableError(
                        f"Sarvam text-to-speech closed the session ({event.close_code}: {event.reason})"
                    )
        except TimeoutError:
            self._tts.pop(language, None)
            await session.aclose()
            raise ProviderUnavailableError("Sarvam text-to-speech sent no audio in time") from None
        finally:
            await events.aclose()  # type: ignore[attr-defined]
        if leftover:
            await self._play(leftover + bytes(-len(leftover) % 2))

    async def _play(self, pcm: bytes) -> None:
        await self._source.capture_frame(rtc.AudioFrame(pcm, TTS_SAMPLE_RATE, 1, len(pcm) // 2))

    async def _finish_speaking(self) -> None:
        """Wait until the caller has heard everything, then listen again."""
        if not self._speaking:
            return
        try:
            await self._source.wait_for_playout()
            await asyncio.sleep(_LISTEN_AGAIN_DELAY_S)
        finally:
            self._speaking = False
