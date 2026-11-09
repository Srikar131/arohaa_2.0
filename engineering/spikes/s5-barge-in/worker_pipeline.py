"""A Pipecat worker for the local barge-in experiments, on `pipecat-ai==1.15.0` and the local LiveKit stack.

It joins a LiveKit room and exposes exactly what the experiments need: publish known audio, raise a real
`InterruptionFrame` (which clears Pipecat's output queue and the `AudioSource` queue), apply the ducking gain
at the output mixer (SC-163), and report what arrives from the room (frame sizes, sample rates, voice onset
from Silero VAD). Everything is on `perf_counter`, the same clock as the SIP user agent, in one process.

Pipecat and LiveKit are imported only inside `ExperimentWorker`, so the rest of this spike can be tested
without them.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any, Final

from gain_stage import DuckingController, build_ducking_mixer
from s5_config import SAMPLE_RATE

_WORKER_IDENTITY: Final = "arohha-s5-worker"
_CONNECT_TIMEOUT_S: Final = 15.0
#: Silero's documented default start window. Lowering it is one of the E-05 settings.
DEFAULT_VAD_START_SECS: Final = 0.2


def build_access_token(api_key: str, api_secret: str, room: str, identity: str = _WORKER_IDENTITY) -> str:
    """A LiveKit access token that lets the worker join `room` and publish."""
    from livekit import api

    return (
        api.AccessToken(api_key, api_secret)
        .with_identity(identity)
        .with_grants(api.VideoGrants(room_join=True, room=room))
        .to_jwt()
    )


@dataclass
class WorkerSettings:
    """How one worker is configured. `queue_size_ms=0` uses LiveKit's unbuffered 10 ms path."""

    livekit_url: str
    token: str
    room: str
    queue_size_ms: int
    vad_start_secs: float = DEFAULT_VAD_START_SECS
    sample_rate: int = SAMPLE_RATE


@dataclass
class InputObservations:
    """What the worker saw arriving from the room, kept for E-05 and E-08."""

    frame_sizes: set[int] = field(default_factory=set)
    sample_rates: set[int] = field(default_factory=set)
    frames: int = 0
    first_voice_at: float | None = None
    vad_onsets: list[float] = field(default_factory=list)


class ExperimentWorker:
    """Runs one Pipecat pipeline for one experiment trial."""

    def __init__(
        self,
        settings: WorkerSettings,
        controller: DuckingController,
        *,
        on_vad_onset: Callable[[float], None] | None = None,
        clock: Callable[[], float] = perf_counter,
    ) -> None:
        self._settings = settings
        self._controller = controller
        self._on_vad_onset = on_vad_onset
        self._clock = clock
        self.observations = InputObservations()
        self._transport: Any = None
        self._worker: Any = None
        self._runner: Any = None
        self._runner_task: asyncio.Task[None] | None = None
        self._frame_factory: Callable[[bytes], Any] | None = None
        self._interrupt_factory: Callable[[], Any] | None = None
        self._connected = asyncio.Event()
        self.track_subscribed = asyncio.Event()

    @property
    def chunks_10ms(self) -> int:
        """The output write size. The `queue_size_ms=0` path must be given exactly 10 ms at a time."""
        return 1 if self._settings.queue_size_ms == 0 else 4

    async def start(self) -> None:
        """Build the pipeline, join the room, and wait until it is connected and subscribed."""
        from pipecat.audio.vad.silero import SileroVADAnalyzer
        from pipecat.audio.vad.vad_analyzer import VADParams, VADState
        from pipecat.frames.frames import InputAudioRawFrame, InterruptionFrame, OutputAudioRawFrame
        from pipecat.pipeline.pipeline import Pipeline
        from pipecat.pipeline.worker import PipelineParams, PipelineWorker
        from pipecat.processors.frame_processor import FrameProcessor
        from pipecat.transports.livekit.transport import LiveKitParams, LiveKitTransport
        from pipecat.workers.runner import WorkerRunner

        settings = self._settings
        rate = settings.sample_rate
        observations = self.observations
        clock = self._clock
        on_vad_onset = self._on_vad_onset
        vad = SileroVADAnalyzer(sample_rate=rate, params=VADParams(start_secs=settings.vad_start_secs))
        vad.set_sample_rate(rate)

        class InputProbe(FrameProcessor):
            """Watches audio arriving from the room and raises the VAD onset when Silero reports speech."""

            def __init__(self) -> None:
                super().__init__()
                self._was_speaking = False

            async def process_frame(self, frame: Any, direction: Any) -> None:
                await super().process_frame(frame, direction)
                if isinstance(frame, InputAudioRawFrame):
                    observations.frames += 1
                    observations.frame_sizes.add(len(frame.audio))
                    observations.sample_rates.add(frame.sample_rate)
                    state = await vad.analyze_audio(frame.audio)
                    if state == VADState.SPEAKING and not self._was_speaking:
                        self._was_speaking = True
                        now = clock()
                        observations.vad_onsets.append(now)
                        if observations.first_voice_at is None:
                            observations.first_voice_at = now
                        if on_vad_onset is not None:
                            on_vad_onset(now)
                    elif state == VADState.QUIET:
                        self._was_speaking = False
                await self.push_frame(frame, direction)

        transport = LiveKitTransport(
            settings.livekit_url,
            settings.token,
            settings.room,
            params=LiveKitParams(
                audio_in_enabled=True,
                audio_in_sample_rate=rate,
                audio_out_enabled=True,
                audio_out_sample_rate=rate,
                audio_out_10ms_chunks=self.chunks_10ms,
                audio_out_mixer=build_ducking_mixer(self._controller),
                audio_out_queue_size_ms=settings.queue_size_ms,
            ),
        )

        @transport.event_handler("on_connected")
        async def on_connected(_transport: Any) -> None:
            self._connected.set()

        @transport.event_handler("on_audio_track_subscribed")
        async def on_audio_track_subscribed(_transport: Any, _participant_id: str) -> None:
            self.track_subscribed.set()

        self._transport = transport
        pipeline = Pipeline([transport.input(), InputProbe(), transport.output()])
        self._worker = PipelineWorker(
            pipeline,
            params=PipelineParams(audio_in_sample_rate=rate, audio_out_sample_rate=rate),
            idle_timeout_secs=None,
            enable_rtvi=False,
        )
        self._runner = WorkerRunner(handle_sigint=False)
        await self._runner.add_workers(self._worker)
        self._runner_task = asyncio.create_task(self._runner.run(auto_end=False))
        self._frame_factory = lambda pcm: OutputAudioRawFrame(audio=pcm, sample_rate=rate, num_channels=1)
        self._interrupt_factory = InterruptionFrame
        await asyncio.wait_for(self._connected.wait(), _CONNECT_TIMEOUT_S)

    async def play(self, pcm: bytes) -> None:
        """Queue audio into the output, exactly as TTS audio enters it."""
        assert self._frame_factory is not None
        await self._worker.queue_frame(self._frame_factory(pcm))

    def local_queue_seconds(self) -> float:
        """Audio still waiting in LiveKit's `AudioSource`, in seconds.

        LiveKit exposes this as `queued_duration` (P0-V3 Q3). Pipecat keeps the source in a private attribute,
        so this reaches for it directly: acceptable in a spike, to be replaced by a proper hook in the worker.
        """
        source = self._transport._client._audio_source
        return float(source.queued_duration) if source is not None else 0.0

    async def interrupt(self) -> float:
        """Raise a real interruption and return the moment it was raised."""
        assert self._interrupt_factory is not None
        raised_at = self._clock()
        await self._worker.queue_frame(self._interrupt_factory())
        return raised_at

    async def stop(self) -> None:
        """Cancel the pipeline and wait for the runner to finish."""
        if self._worker is not None:
            await self._worker.cancel()
        if self._runner_task is not None:
            await self._runner_task
