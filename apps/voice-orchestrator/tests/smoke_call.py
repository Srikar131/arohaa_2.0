"""A whole call without a person, for a smoke check of the voice loop on real vendors.

A second participant joins the same LiveKit room as the agent and speaks questions that were
synthesized beforehand, one after each answer. It reports what the agent heard and said and how
long the caller waited: from the last sample of the question to the first sound of the answer.

The fact list is compiled from the TOML file, so this needs no database. Run it where the worker
runs, with the worker's environment (LIVEKIT_*, SARVAM_API_KEY, GOOGLE_*):

    python smoke_call.py /path/to/tenants/arohha/facts.toml

It is not a pytest module. It costs a few rupees of Sarvam and Gemini usage per run.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import secrets
import statistics
import sys
import time
import uuid
from datetime import timedelta
from pathlib import Path

from call_session import AGENT_IDENTITY, CallSession, CallSettings, EngineOptions
from livekit import api as livekit_api
from livekit import rtc
from pipeline.fact_list import read_fact_list
from providers.sarvam import SarvamBulbulTts, SarvamRealtimeAsr
from providers.vertex_gemini import VertexGeminiLlm
from tenant_facts import tenant_facts

from arohha_contracts.providers import SARVAM_TTS_MODEL, TtsAudioChunk, TtsSessionConfig, TtsUtteranceDone

CALLER_RATE = 16000
FRAME_MS = 20
FRAME_BYTES = CALLER_RATE * 2 * FRAME_MS // 1000
LOUD_PEAK = 600
# The caller's voices differ from the agent's, as on a real call.
QUESTIONS = (
    ("te-IN", "pooja_te_conversation", "నిమిషానికి ధర ఎంత అండి?"),
    ("hi-IN", "ritu_hi_conversation", "एक मिनट का कितना चार्ज लगता है?"),
    ("en-IN", "dev_en_conversational", "What is the price per minute?"),
    ("te-IN", "pooja_te_conversation", "మీరు outbound calls కూడా చేస్తారా?"),
    ("en-IN", "dev_en_conversational", "Can you give me a discount?"),
)


async def synthesize(tts: SarvamBulbulTts, language: str, voice: str, text: str) -> bytes:
    session = await tts.open_session(
        TtsSessionConfig(SARVAM_TTS_MODEL, language, voice, sample_rate_hz=CALLER_RATE, codec="linear16")
    )
    audio = bytearray()
    try:
        await session.send_text(text)
        await session.flush()
        async for event in session.events():
            if isinstance(event, TtsAudioChunk):
                audio.extend(event.audio)
            elif isinstance(event, TtsUtteranceDone):
                break
            else:
                raise RuntimeError(f"caller clip failed: {event}")
    finally:
        await session.aclose()
    return bytes(audio[: len(audio) - len(audio) % FRAME_BYTES])


class Caller:
    """Speaks the clips into the room in real time and listens for the agent's voice."""

    def __init__(self, clips: list[bytes]) -> None:
        self._clips = clips
        self.room = rtc.Room()
        self._source = rtc.AudioSource(CALLER_RATE, 1, queue_size_ms=60)
        self._agent_last_loud: float | None = None
        self._agent_first_loud_after: float | None = None
        self._mark: float | None = None
        self.transcript: list[dict[str, str]] = []
        self.waits_ms: list[int] = []

    def _on_data(self, packet: rtc.DataPacket) -> None:
        self.transcript.append(json.loads(packet.data.decode()))

    def _on_track(self, track: rtc.Track, *_: object) -> None:
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            asyncio.create_task(self._listen(track))  # noqa: RUF006

    async def _listen(self, track: rtc.Track) -> None:
        async for event in rtc.AudioStream(
            track, sample_rate=CALLER_RATE, num_channels=1, frame_size_ms=FRAME_MS
        ):
            samples = memoryview(event.frame.data.tobytes()).cast("h")
            if max(max(samples), -min(samples)) >= LOUD_PEAK:
                now = time.perf_counter()
                self._agent_last_loud = now
                if self._mark is not None and self._agent_first_loud_after is None:
                    self._agent_first_loud_after = now

    async def _send(self, pcm: bytes, started: float, sent_frames: int) -> int:
        """Send audio at the speed of speech, one frame every 20 ms on the wall clock."""
        for start in range(0, len(pcm), FRAME_BYTES):
            frame = pcm[start : start + FRAME_BYTES]
            await self._source.capture_frame(rtc.AudioFrame(frame, CALLER_RATE, 1, len(frame) // 2))
            sent_frames += 1
            delay = started + sent_frames * FRAME_MS / 1000 - time.perf_counter()
            if delay > 0:
                await asyncio.sleep(delay)
        return sent_frames

    async def _silence_until_agent_done(
        self, started: float, sent: int, quiet_s: float, limit_s: float
    ) -> int:
        """Send silence until the agent has spoken and then been quiet for ``quiet_s``."""
        deadline = time.perf_counter() + limit_s
        silence = bytes(FRAME_BYTES)
        while time.perf_counter() < deadline:
            sent = await self._send(silence, started, sent)
            heard = self._agent_first_loud_after if self._mark is not None else self._agent_last_loud
            if (
                heard is not None
                and self._agent_last_loud is not None
                and time.perf_counter() - self._agent_last_loud >= quiet_s
            ):
                return sent
        raise TimeoutError("the agent did not answer in time")

    async def run(self, url: str, token: str) -> None:
        self.room.on("track_subscribed", self._on_track)
        self.room.on("data_received", self._on_data)
        await self.room.connect(url, token)
        track = rtc.LocalAudioTrack.create_audio_track("caller-mic", self._source)
        await self.room.local_participant.publish_track(
            track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        )
        started = time.perf_counter()
        sent = await self._silence_until_agent_done(started, 0, quiet_s=1.2, limit_s=40)  # the greeting
        for clip in self._clips:
            sent = await self._send(clip, started, sent)
            self._mark = time.perf_counter()
            self._reset_first_loud_marker()
            sent = await self._silence_until_agent_done(started, sent, quiet_s=1.5, limit_s=30)
            assert self._agent_first_loud_after is not None
            self.waits_ms.append(round((self._agent_first_loud_after - self._mark) * 1000))
        await self.room.disconnect()

    def _reset_first_loud_marker(self) -> None:
        self._agent_first_loud_after = None


def token(room: str, identity: str) -> str:
    grants = livekit_api.VideoGrants(room_join=True, room=room)
    return (
        livekit_api.AccessToken(os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
        .with_identity(identity)
        .with_grants(grants)
        .with_ttl(timedelta(minutes=10))
        .to_jwt()
    )


async def main(facts_path: Path, count: int) -> int:
    compiled = read_fact_list(facts_path)
    facts = tenant_facts(
        compiled.tenant.slug,
        None,
        compiled.maps_document(str(uuid.UUID(int=0)), 1),
        compiled.canonical_json,
        compiled.prompt_prefix,
    )
    llm = VertexGeminiLlm.from_environ(os.environ)
    asr = SarvamRealtimeAsr.from_environ(os.environ)
    tts = SarvamBulbulTts.from_environ(os.environ)
    questions = QUESTIONS[:count]
    try:
        await llm.warm_up()
        clips = [await synthesize(tts, language, voice, text) for language, voice, text in questions]
        room = f"smoke-{secrets.token_hex(4)}"
        url = os.environ["LIVEKIT_URL"]
        model = os.environ.get("GEMINI_PRIMARY_MODEL", "gemini-3.5-flash")
        session = CallSession(
            CallSettings(
                url, token(room, AGENT_IDENTITY), room, EngineOptions(llm_model=model), max_seconds=240
            ),
            facts,
            llm,
            asr,
            tts,
        )
        caller = Caller(clips)
        agent = asyncio.create_task(session.run())
        try:
            await caller.run(url, token(room, "smoke-caller"))
        finally:
            await asyncio.wait_for(agent, 20)
    finally:
        await llm.aclose()
        await asr.aclose()
        await tts.aclose()

    print("\n--- what the caller's side saw ---")
    for line in caller.transcript:
        print(f"{line['speaker']:>6}: {line['text']}")
    print("\n--- caller stopped speaking to first sound of the answer ---")
    for (language, _, text), wait in zip(questions, caller.waits_ms, strict=True):
        print(f"{wait:>6} ms  [{language}] {text}")
    waits = sorted(caller.waits_ms)
    print(f"median {round(statistics.median(waits))} ms, slowest {waits[-1]} ms, over {len(waits)} turns")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run one synthetic call through the voice loop.")
    parser.add_argument("facts", type=Path, help="the tenant's fact list TOML file")
    parser.add_argument("--questions", type=int, default=len(QUESTIONS), help="how many questions to ask")
    arguments = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    raise SystemExit(asyncio.run(main(arguments.facts, arguments.questions)))
