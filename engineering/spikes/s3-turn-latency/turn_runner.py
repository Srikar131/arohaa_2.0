"""One real sequential turn, on one monotonic clock, from the caller's last voiced sample to the first audio
byte.

This answers the founder's first question (P0-S3): how long from the end of the caller's speech to the first
spoken clause, including the control header and the verifier (SC-001).

The clock is `perf_counter`. `t0` is computed from the sample position where the voice ends. Frames are
delivered in real time, and the stages below are read from real events rather than added up from percentiles
(SC-058):

    T_vad            t0 to turn complete (Silero stop window plus Smart Turn), Krisp mocked (FR-10)
    T_asr_final      turn complete to the final transcript, on the VAD-driven manual-endpoint socket
    T_llm_ttft       request sent to the first text chunk
    T_header         request sent to the end of the control header
    T_first_clause   request sent to the first clause boundary after the header
    T_verify         the real Zero-Guess verifier on the real header and clause
    T_normalize      not measured: Track A is not built yet (Doc 11's 1.8 ms is an unmeasured budget)
    T_tts_ttfb       text written to the socket to the first audio byte
    T_total          t0 to the first audio byte, read as one end-to-end interval

`speech_end` goes to the ASR the moment VAD reports the caller stopped, in parallel with Smart Turn, as
Pipecat 1.15.0 does. `T_asr_final` is therefore only the part of finalization still pending after the turn is
complete.

Smart Turn is asked at every VAD stop, as `TurnAnalyzerUserTurnStopStrategy` does in Pipecat 1.15.0, because
a caller can pause inside a sentence and carry on. Each stretch of speech is its own ASR segment
(`speech_start` when VAD says the caller resumed, `speech_end` at each stop), and the turn's transcript is the
segments' finals in order. Earlier runs asked only at the first stop, so a pause inside a sentence sent the
turn to the 3 s silence fallback with a cut-off transcript. Records carry `harness_revision` so the two can
be told apart.

Nothing unverified reaches TTS (FR-03): a blocked clause is replaced by the safe escalation script, as the
orchestrator would do, and the record says which one was spoken.

Reservations and settlements with the spend guard happen outside the timed path, before the audio starts and
after the first audio byte, because each is several milliseconds of disk I/O.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import _s3_bootstrap  # noqa: F401
import connect_time
from caller_clips import CallerClip
from clause_chunker import Clause, ClauseChunker
from header_check import MAX_HEADER_BYTES, HeaderCheck, HeaderValidator
from llm_stream import GeminiStreamer, LlmRequestPlan, PromptSource, StreamHandle
from pipeline.zero_guess_verifier import CompiledMaps, SessionFacts, VerifyResult
from prompt_variants import HEADER_STYLE_FULL
from realtime_clock import FramePacer
from s2_billing import BillingOutcome, record_outcome
from s3_config import SAMPLE_RATE, spend_guard
from s3_pricing import (
    UNIT_AUDIO_SECONDS,
    UNIT_CHARACTERS,
    VENDOR_SARVAM,
    billed_seconds,
)
from sarvam_asr import AsrError, AsrFinal, AsrNotEnabled, AsrSession
from synthetic_call import ScheduledTurn, safe_escalation_text, verify_clause
from tts_clients import TtsClient, TtsError, TtsResult
from turn_detection import DetectorEvent, TurnDetector, TurnVerdict
from vertex_client import StreamCapture

_MS: Final = 1000.0
#: The first clause cannot exceed the LLM output cap, so this bounds the TTS reservation for it.
_MAX_CLAUSE_CHARACTERS: Final = 2048
#: Stored on every record, so results from before this behaviour existed can be told apart.
HARNESS_REVISION: Final = "smart_turn_at_every_vad_stop"
#: The first segment gets the socket's full timeout. A later one gets less, because a turn that already has
#: text can go ahead without a segment the server never finalized.
_LATER_SEGMENT_FINAL_TIMEOUT_S: Final = 3.0

OpenAsr = Callable[[Any], Awaitable[AsrSession]]


@dataclass(frozen=True)
class RunConfig:
    """One configuration under test."""

    config_id: str
    detector: str
    vad_stop_secs: float
    asr_endpoint: str
    asr_model: str
    asr_chunk_ms: int
    llm_model: str
    cache_mode: str
    tts_vendor: str
    header_style: str = HEADER_STYLE_FULL

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RunServices:
    """Everything one configuration uses. Tests inject fakes, and the real wiring is in `run_s3` and
    `smoke`."""

    clock: Callable[[], float]
    pacer_factory: Callable[[], FramePacer]
    detector: TurnDetector
    open_asr: OpenAsr
    tts: TtsClient
    llm: GeminiStreamer
    prompt_source: PromptSource
    guard: spend_guard.SpendGuard
    maps: CompiledMaps
    session_facts: SessionFacts
    header_validator: HeaderValidator
    verify: Callable[..., VerifyResult] = verify_clause
    redact: Callable[[Any], Any] = field(default=lambda value: value)


@dataclass
class _FirstClause:
    """What the LLM stream produced up to the first clause."""

    first_token_at: float | None = None
    header_line: str | None = None
    header_at: float | None = None
    header_too_long: bool = False
    clause: Clause | None = None
    clause_at: float | None = None
    stream_ended: bool = False


@dataclass
class _Outcome:
    """What the teardown and billing steps need to know after the timed path."""

    asr_session: AsrSession | None = None
    asr_billed_seconds: float | None = None
    llm_handle: StreamHandle | None = None
    llm_capture: StreamCapture | None = None
    tts_result: TtsResult | None = None
    spoken_text: str | None = None


class _TurnFailure(Exception):
    """A vendor or protocol failure that ends the turn, recorded against the failing stage."""

    def __init__(self, stage: str, detail: str) -> None:
        super().__init__(f"{stage}: {detail}")
        self.stage = stage
        self.detail = detail


def _ms(start: float | None, end: float | None) -> float | None:
    """Milliseconds between two event times, or None when either did not happen."""
    if start is None or end is None:
        return None
    return round((end - start) * _MS, 3)


class TurnRunner:
    """Runs one turn at a time for one configuration."""

    def __init__(self, config: RunConfig, services: RunServices) -> None:
        self.config = config
        self.services = services

    async def run_turn(self, scheduled: ScheduledTurn) -> dict[str, Any]:
        """Run one turn. Reservations and settlements bracket the timed path and never fall inside it."""
        services = self.services
        config = self.config
        prompt = services.prompt_source.for_turn()
        plan = services.llm.prepare(prompt, scheduled.turn.history)
        worst_asr_seconds = billed_seconds(scheduled.clip.max_frames * 0.02)
        outcome = _Outcome()
        with (
            services.guard.paid_call(
                spend_guard.VENDOR_VERTEX,
                config.llm_model,
                plan.worst_case_units,
                note=f"{config.config_id} llm {scheduled.turn.turn_id}",
            ) as llm_call,
            services.guard.paid_call(
                VENDOR_SARVAM,
                config.asr_model,
                {UNIT_AUDIO_SECONDS: worst_asr_seconds},
                note=f"{config.config_id} asr {scheduled.turn.turn_id}",
            ) as asr_call,
            services.guard.paid_call(
                services.tts.vendor,
                services.tts.model,
                {UNIT_CHARACTERS: _MAX_CLAUSE_CHARACTERS},
                note=f"{config.config_id} tts {scheduled.turn.turn_id}",
            ) as tts_call,
        ):
            record = await self._timed_turn(scheduled, plan, outcome)
            self._settle(outcome, record, llm_call, asr_call, tts_call)
        return services.redact(record)

    # ---- the timed path -----------------------------------------------------------------------------

    async def _timed_turn(
        self, scheduled: ScheduledTurn, plan: LlmRequestPlan, outcome: _Outcome
    ) -> dict[str, Any]:
        record = self._new_record(scheduled)
        try:
            await self._run_stages(scheduled, plan, outcome, record)
        except _TurnFailure as failure:
            record["failed_stage"] = failure.stage
            record["failure_detail"] = failure.detail
        except (AsrError, TtsError) as exc:
            record["failed_stage"] = "vendor_error"
            record["failure_detail"] = str(exc)
        finally:
            await self._close_vendors(outcome)
        self._add_after_stream_fields(record, outcome)
        record["ok"] = record["failed_stage"] is None and record["stages_ms"].get("t_total_ms") is not None
        return record

    async def _run_stages(
        self,
        scheduled: ScheduledTurn,
        plan: LlmRequestPlan,
        outcome: _Outcome,
        record: dict[str, Any],
    ) -> None:
        services = self.services
        clock = services.clock
        language = scheduled.language
        clip: CallerClip = scheduled.clip

        # 1. Sockets are ready before any audio flows. None of this is part of the timed path.
        try:
            await services.tts.prepare(language)
        except TtsError as exc:
            raise _TurnFailure("tts_prepare", str(exc)) from None
        try:
            asr = await services.open_asr(language)
        except AsrNotEnabled as exc:
            raise _TurnFailure("asr_not_enabled", str(exc)) from None
        except AsrError as exc:
            raise _TurnFailure("asr_open", str(exc)) from None
        outcome.asr_session = asr
        services.detector.begin_turn(clip.voice_end_sample)
        await asr.speech_start()

        # 2. Stream the caller audio in real time, frame by frame. t0 is fixed by the audio, not by the code.
        pacer = services.pacer_factory()
        stream_start = pacer.start()
        t0 = stream_start + clip.voice_end_sample / SAMPLE_RATE
        record["t0_stream_offset_s"] = round(clip.voice_end_sample / SAMPLE_RATE, 6)
        first_vad_stopped_at: float | None = None
        vad_stopped_at: float | None = None
        vad_stop_count = 0
        turn_complete_at: float | None = None
        smart_turn_verdict: str | None = None
        smart_turn_ms: float | None = None
        fallback_timeout = False
        # `speech_start` went out before the audio, so the first segment is already open.
        asr_segment_open = True
        asr_segments_ended = 0

        async def end_asr_segment() -> None:
            nonlocal asr_segment_open, asr_segments_ended
            if asr_segment_open:
                await asr.speech_end()
                asr_segment_open = False
                asr_segments_ended += 1

        frame_index = 0
        while turn_complete_at is None:
            if frame_index >= clip.max_frames:
                raise _TurnFailure("turn_detection_timeout", "no turn completion before the silence limit")
            frame = clip.frame_at(frame_index)
            await pacer.wait_for_frame(frame_index)
            await asr.send_audio(frame)
            for event in await services.detector.on_frame(frame):
                if event is DetectorEvent.SPEECH_STARTED:
                    if not asr_segment_open:
                        await asr.speech_start()
                        asr_segment_open = True
                elif event is DetectorEvent.VAD_STOPPED:
                    vad_stopped_at = clock()
                    if first_vad_stopped_at is None:
                        first_vad_stopped_at = vad_stopped_at
                    vad_stop_count += 1
                    await end_asr_segment()
                    verdict_started = clock()
                    verdict = await services.detector.evaluate_turn()
                    verdict_done = clock()
                    smart_turn_ms = _ms(verdict_started, verdict_done)
                    smart_turn_verdict = verdict.value
                    if verdict is TurnVerdict.COMPLETE:
                        turn_complete_at = verdict_done
                elif event is DetectorEvent.TURN_FALLBACK_COMPLETE and turn_complete_at is None:
                    if vad_stopped_at is None:
                        vad_stopped_at = first_vad_stopped_at = clock()
                    await end_asr_segment()
                    turn_complete_at = clock()
                    fallback_timeout = True
            frame_index += 1

        record["pacing"] = pacer.summary()

        # 3. One final transcript per finished segment, in order. They may arrive before or after the turn is
        # complete, and the last one's arrival is what the turn waits for.
        finals, missing_finals = await self._collect_finals(asr, asr_segments_ended)
        final: AsrFinal = finals[-1]
        transcript = " ".join(text for text in (item.text.strip() for item in finals) if text)
        record["transcript"] = transcript
        if not transcript:
            raise _TurnFailure("asr_empty", "the final transcript was empty")

        # 4. The LLM stream. Both the turn and the transcript must be in before it starts (SC-001).
        llm_started_at = clock()
        outcome.llm_handle = services.llm.start(plan, transcript)
        first = await self._find_first_clause(outcome.llm_handle)

        # 5. The verifier, on the real header and clause.
        clause_text = first.clause.text if first.clause is not None else ""
        verify_started = clock()
        result: VerifyResult = services.verify(
            first.header_line or "",
            clause_text,
            services.maps,
            services.session_facts,
            caller_last_turn=transcript,
            language=language,
        )
        verify_done = clock()
        spoken_text = clause_text if result.passed and clause_text else safe_escalation_text(language)
        outcome.spoken_text = spoken_text

        # 6. TTS: this first audio byte is the first thing the caller would hear.
        tts_started_at = clock()
        tts_result = await services.tts.speak(spoken_text, language)
        outcome.tts_result = tts_result
        tts_finished = clock()

        # 7. Everything after this point is bookkeeping. The stream and sockets are finished in
        # `_close_vendors`.
        record.update(
            {
                "transcript": transcript,
                "vad_stop_count": vad_stop_count,
                "asr_segments": asr_segments_ended,
                "asr_finals_missing": missing_finals,
                "asr_open_rate_limit_retries": getattr(asr, "rate_limit_retries", 0),
                "smart_turn_probability": getattr(services.detector, "last_probability", None),
                "header_line": first.header_line,
                "header_too_long": first.header_too_long,
                "first_clause_text": clause_text,
                "first_clause_kind": first.clause.kind if first.clause is not None else None,
                "spoken_text": spoken_text,
                "spoken_source": "llm_clause" if spoken_text == clause_text else "safe_escalation_script",
                "verifier_outcome": result.outcome,
                "smart_turn_verdict": smart_turn_verdict,
                "smart_turn_inference_ms": smart_turn_ms,
                "smart_turn_fallback_timeout": fallback_timeout,
                "asr_partial_count": asr.partial_count,
                "asr_first_partial_before_end_of_speech_ms": _ms(asr.first_partial_at, t0),
                "tts_audio_bytes": tts_result.audio_bytes,
                "tts_error": tts_result.error,
            }
        )
        timeline = {
            "turn_complete": _ms(t0, turn_complete_at),
            "first_vad_stopped": _ms(t0, first_vad_stopped_at),
            "vad_stopped": _ms(t0, vad_stopped_at),
            "asr_final_arrival": _ms(t0, final.arrival),
            "llm_started": _ms(t0, llm_started_at),
            "llm_first_token": _ms(t0, first.first_token_at),
            "llm_header": _ms(t0, first.header_at),
            "llm_first_clause": _ms(t0, first.clause_at),
            "verify_done": _ms(t0, verify_done),
            "tts_started": _ms(t0, tts_started_at),
            "tts_first_audio": _ms(t0, tts_result.first_audio_at),
            "tts_call_returned": _ms(t0, tts_finished),
        }
        record["timeline_ms"] = timeline
        stages = record["stages_ms"]
        stages["t_vad_ms"] = _ms(t0, turn_complete_at)
        stages["t_asr_final_ms"] = max(0.0, _ms(turn_complete_at, final.arrival) or 0.0)
        stages["t_verify_ms"] = _ms(verify_started, verify_done)
        stages["t_tts_ttfb_ms"] = _ms(tts_result.sent_at, tts_result.first_audio_at)
        stages["t_total_ms"] = _ms(t0, tts_result.first_audio_at)

        # Stage times from the request-sent moment are filled in once the stream capture exists.
        record["_stream_marks"] = {
            "first_token_at": first.first_token_at,
            "header_at": first.header_at,
            "clause_at": first.clause_at,
        }
        if tts_result.error is not None or tts_result.first_audio_at is None:
            raise _TurnFailure("tts", tts_result.error or "no audio arrived")

    async def _collect_finals(self, asr: AsrSession, segments: int) -> tuple[list[AsrFinal], int]:
        """One final per finished segment, in order, and how many later ones never arrived."""
        finals: list[AsrFinal] = []
        for index in range(segments):
            try:
                if index == 0:
                    finals.append(await asr.wait_final())
                else:
                    finals.append(await asr.wait_final(_LATER_SEGMENT_FINAL_TIMEOUT_S))
            except AsrError as exc:
                if not finals:
                    raise _TurnFailure("asr_final", str(exc)) from None
                return finals, segments - len(finals)
        return finals, 0

    async def _find_first_clause(self, handle: StreamHandle) -> _FirstClause:
        """Read the stream up to the first clause: header line first, then the clause chunker."""
        state = _FirstClause()
        chunker = ClauseChunker()
        text = ""
        last_arrival: float | None = None
        while True:
            chunk = await handle.next_chunk()
            if chunk is None:
                state.stream_ended = True
                break
            last_arrival = chunk.arrival
            if state.first_token_at is None:
                state.first_token_at = chunk.arrival
            text += chunk.text
            clauses: list[Clause]
            if state.header_line is None:
                newline = text.find("\n")
                if newline < 0:
                    # SC-036: no newline within 512 bytes is a verifier failure, and nothing can be spoken.
                    if len(text.encode("utf-8")) >= MAX_HEADER_BYTES:
                        state.header_too_long = True
                        return state
                    continue
                state.header_line = text[:newline].removesuffix("\r")
                state.header_at = chunk.arrival
                clauses = chunker.feed(text[newline + 1 :])
            else:
                clauses = chunker.feed(chunk.text)
            if clauses:
                state.clause = clauses[0]
                state.clause_at = chunk.arrival
                return state
        # The stream ended. The last boundary, if any, becomes known at the final delta.
        if state.header_line is not None:
            clauses = chunker.finish()
            if clauses:
                state.clause = clauses[0]
                state.clause_at = last_arrival
        return state

    # ---- teardown and billing -----------------------------------------------------------------------

    async def _close_vendors(self, outcome: _Outcome) -> None:
        """Finish the LLM stream and the ASR session. Outside the timed path and always run."""
        if outcome.llm_handle is not None:
            try:
                outcome.llm_capture = await outcome.llm_handle.finish()
            except Exception as exc:
                self._note_llm_failure(outcome, f"{type(exc).__name__}: {exc}")
        if outcome.asr_session is not None:
            try:
                outcome.asr_billed_seconds = await outcome.asr_session.close()
            except AsrError:
                outcome.asr_billed_seconds = None

    def _note_llm_failure(self, outcome: _Outcome, detail: str) -> None:
        capture = StreamCapture()
        capture.exception = detail
        outcome.llm_capture = capture

    def _settle(
        self,
        outcome: _Outcome,
        record: dict[str, Any],
        llm_call: spend_guard.PaidCall,
        asr_call: spend_guard.PaidCall,
        tts_call: spend_guard.PaidCall,
    ) -> None:
        """Report actual usage to the guard. Unknown outcomes keep the worst-case estimate as spent."""
        if outcome.asr_session is None:
            asr_call.not_billed("the ASR session never opened")
        else:
            seconds = (
                outcome.asr_billed_seconds
                if outcome.asr_billed_seconds is not None
                else outcome.asr_session.sent_seconds
            )
            source = "session.end" if outcome.asr_billed_seconds is not None else "streamed audio"
            asr_call.actual({UNIT_AUDIO_SECONDS: billed_seconds(seconds)}, note=f"seconds from {source}")
            record["asr_billed_seconds"] = seconds
            record["asr_billed_source"] = source

        if outcome.llm_capture is None:
            llm_call.not_billed("the LLM was not called")
            record["llm_billing"] = "not_billed"
        else:
            billing: BillingOutcome = record_outcome(llm_call, outcome.llm_capture, self.config.llm_model)
            record["llm_billing"] = billing.kind
            record["llm_cost_inr"] = str(billing.cost_inr) if billing.cost_inr is not None else None

        result = outcome.tts_result
        if result is None:
            tts_call.not_billed("TTS was not called")
            record["tts_billing"] = "not_billed"
        elif result.audio_bytes == 0 and result.error is not None:
            tts_call.not_billed(f"vendor error: {result.error[:200]}")
            record["tts_billing"] = "not_billed"
        else:
            tts_call.actual({UNIT_CHARACTERS: len(outcome.spoken_text or "")})
            record["tts_billing"] = "actual"

    # ---- records --------------------------------------------------------------------------------------

    def _new_record(self, scheduled: ScheduledTurn) -> dict[str, Any]:
        turn = scheduled.turn
        clip = scheduled.clip
        config = self.config
        return {
            "harness_revision": HARNESS_REVISION,
            "turn_id": turn.turn_id,
            "config_id": config.config_id,
            "config": config.as_dict(),
            "detector": self.services.detector.describe(),
            "time_utc": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "language_mode": scheduled.language.mode,
            "intent": turn.intent,
            "history_kind": turn.history_kind,
            "expected_status": turn.expected_status,
            "warmup": scheduled.warmup,
            "gold_text": turn.user_text,
            "clip": {
                "clip_id": clip.clip_id,
                "voice": clip.voice,
                "duration_s": round(clip.duration_s, 3),
                "voice_end_sample": clip.voice_end_sample,
            },
            "ok": False,
            "failed_stage": None,
            "failure_detail": None,
            "transcript": None,
            "header_line": None,
            "first_clause_text": None,
            "spoken_text": None,
            "verifier_outcome": None,
            "stages_ms": {
                "t_vad_ms": None,
                "t_asr_final_ms": None,
                "t_llm_ttft_ms": None,
                "t_header_ms": None,
                "t_first_clause_ms": None,
                "t_verify_ms": None,
                "t_normalize_ms": None,
                "t_tts_ttfb_ms": None,
                "t_total_ms": None,
            },
            "timeline_ms": {},
        }

    def _add_after_stream_fields(self, record: dict[str, Any], outcome: _Outcome) -> None:
        """Fill the stages that need the request-sent time, then fields known only after the stream ended."""
        capture = outcome.llm_capture
        marks = record.pop("_stream_marks", None)
        if capture is not None:
            sent = capture.request_sent_at
            stages = record["stages_ms"]
            if marks is not None:
                stages["t_llm_ttft_ms"] = _ms(sent, marks["first_token_at"])
                stages["t_header_ms"] = _ms(sent, marks["header_at"])
                stages["t_first_clause_ms"] = _ms(sent, marks["clause_at"])
            usage = capture.usage_metadata or {}
            record.update(
                {
                    "llm_status_code": capture.status_code,
                    "llm_exception": capture.exception,
                    "llm_error_text": capture.error_text,
                    "llm_finish_reason": capture.finish_reason,
                    "llm_traffic_type": usage.get("trafficType"),
                    "llm_new_connection_ms": capture.new_connection_ms,
                    "llm_response_text": capture.text,
                    "llm_prompt_tokens": usage.get("promptTokenCount"),
                    "llm_cached_tokens": usage.get("cachedContentTokenCount", 0),
                    "llm_output_tokens": usage.get("candidatesTokenCount"),
                    "llm_thought_tokens": usage.get("thoughtsTokenCount", 0),
                }
            )
            if capture.exception is not None or capture.error_text is not None or capture.status_code != 200:
                record["llm_failed"] = True
                if record.get("failed_stage") is None:
                    record["failed_stage"] = "llm"
                    record["failure_detail"] = capture.exception or capture.error_text
        header_line = record.get("header_line")
        if isinstance(header_line, str):
            check: HeaderCheck = self.services.header_validator.check(header_line)
            record["header_compliant"] = check.compliant
            record["header_within_512_bytes"] = check.within_512_bytes
            record["header_status"] = check.status
            record["header_errors"] = list(check.errors)
        else:
            record["header_compliant"] = False
            record["header_errors"] = ["no complete header line"]
        session = outcome.asr_session
        if session is not None:
            record["asr_endpoint_kind"] = session.endpoint_kind


@dataclass
class ConfigurationResult:
    """The turns one configuration ran."""

    config: RunConfig
    turns_path: Path
    records: list[dict[str, Any]]


@dataclass
class InterleavedRun:
    """Configurations that took turns on one stream of turns, sharing the same connect-time samples."""

    results: list[ConfigurationResult]
    connect_samples: dict[str, list[connect_time.ConnectSample]]
    machine_snapshots: list[dict[str, float]]
    stopped_reason: str | None = None


async def run_interleaved(
    runners: Sequence[TurnRunner],
    turns: Sequence[ScheduledTurn],
    *,
    run_id: str,
    results_dir: Path,
    gap_seconds: float,
    connect_every: int,
    connect_hosts: Sequence[str],
    sleep: Callable[[float], Awaitable[None]],
    measure_connect: Callable[[str], connect_time.ConnectSample] = connect_time.measure_once,
    machine_snapshot: Callable[[], dict[str, float] | None] = connect_time.machine_snapshot,
) -> InterleavedRun:
    """Run the turns one after another, each runner taking its turn in order, writing each as it finishes.

    Alternating runners turn by turn puts every configuration through the same stretch of the network and
    the vendors' load (the S2 benchmark's models ran in different windows, which mixes the model with the
    time window). A spend refusal stops the run. Failed turns are recorded and the run continues, because a
    failure is a real outcome. Connect-time samples are taken between turns on their own sockets, spread
    through the run (FR-11).
    """
    results_dir.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 (before any turn, outside the timed path)
    results = [
        ConfigurationResult(
            config=runner.config,
            turns_path=results_dir / f"turns-{run_id}-{runner.config.config_id}.jsonl",
            records=[],
        )
        for runner in runners
    ]
    run = InterleavedRun(
        results=results, connect_samples={host: [] for host in connect_hosts}, machine_snapshots=[]
    )
    for index, scheduled in enumerate(turns):
        runner = runners[index % len(runners)]
        result = results[index % len(runners)]
        try:
            record = await runner.run_turn(scheduled)
        except spend_guard.SpendGuardError as exc:
            run.stopped_reason = f"{type(exc).__name__}: {exc}"
            break
        result.records.append(record)
        with result.turns_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

        if connect_every and (index + 1) % connect_every == 0:
            for host in connect_hosts:
                sample = await asyncio.to_thread(measure_connect, host)
                run.connect_samples[host].append(sample)
            snapshot = machine_snapshot()
            if snapshot is not None:
                run.machine_snapshots.append(snapshot)
        try:
            await runner.services.tts.ping()
        except Exception as exc:
            record.setdefault("notes", []).append(f"TTS ping failed: {type(exc).__name__}")
        await sleep(gap_seconds)
    return run
