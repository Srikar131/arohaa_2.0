"""The turn pipeline, end to end against scripted vendors on a virtual clock."""

from __future__ import annotations

import asyncio
import io
import json
import math
import struct
import wave
from decimal import Decimal
from pathlib import Path

import pytest
from caller_clips import CallerClip, clip_from_wav
from conversations import Turn
from fact_graph import item_id
from fakes import FakeAsr, FakeLlm, FakeTts, VirtualClock
from header_check import HeaderValidator
from llm_stream import MODE_IMPLICIT, PromptSource
from realtime_clock import FramePacer
from s3_config import LANGUAGE_MODES, SCHEMA_DIR, spend_guard
from s3_pricing import UNIT_AUDIO_SECONDS, VENDOR_SARVAM, build_price_book
from sarvam_asr import AsrError, AsrNotEnabled
from synthetic_call import (
    ScheduledTurn,
    build_compiled_maps,
    build_session_facts,
    safe_escalation_text,
    verify_clause,
)
from turn_detection import DetectorEvent, OracleDetector, TurnVerdict
from turn_runner import RunConfig, RunServices, TurnRunner, run_interleaved

CONSULTATION = item_id("consultation")
VALID_HEADER = json.dumps(
    {
        "status": "VERIFIED",
        "item_price_claims": [{"item_id": CONSULTATION, "quoted_inr": [500]}],
        "escalation": False,
    },
    separators=(",", ":"),
)
SPOKEN_FIRST = "సాధారణ దంత సంప్రదింపు ఫీజు ₹500 మాత్రమే సార్,"
TE = LANGUAGE_MODES["te-IN"]


def tone_wav(seconds: float = 0.6) -> bytes:
    rate = 8000
    frames = b"".join(
        struct.pack("<h", int(12000 * math.sin(2 * math.pi * 800 * n / rate)))
        for n in range(int(seconds * rate))
    )
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(frames)
    return buffer.getvalue()


def make_clip() -> CallerClip:
    return clip_from_wav("clip-1", "synthetic", "pooja_te_conversation", "te-IN", tone_wav())


def make_turn(turn_id: str = "0000-te-IN-price-none") -> Turn:
    return Turn(
        turn_id=turn_id,
        language_mode="te-IN",
        intent="price",
        user_text="రూట్ కెనాల్ ధర ఎంత?",
        history=(),
        history_kind="none",
        expected_status="VERIFIED",
    )


def make_config(detector: str = "oracle_fixed_silence") -> RunConfig:
    return RunConfig(
        config_id="test-config",
        detector=detector,
        vad_stop_secs=0.2,
        asr_endpoint="realtime",
        asr_model="saaras:v3-realtime",
        asr_chunk_ms=20,
        llm_model="gemini-3.5-flash-lite",
        cache_mode="implicit",
        tts_vendor=VENDOR_SARVAM,
    )


def make_guard(tmp_path: Path) -> spend_guard.SpendGuard:
    return spend_guard.SpendGuard(
        spike="S3",
        spike_limit_inr=Decimal("800"),
        price_book=build_price_book(),
        ledger_path=tmp_path / "ledger.csv",
    )


class Harness:
    """Scripted services, with knobs a test can change before running a turn."""

    def __init__(self, tmp_path: Path) -> None:
        self.clock = VirtualClock()
        self.guard = make_guard(tmp_path)
        self.asr = FakeAsr(self.clock, transcript="రూట్ కెనాల్ ధర ఎంత?")
        self.tts = FakeTts(self.clock)
        self.llm = FakeLlm(
            self.clock,
            [(0.09, VALID_HEADER + "\n"), (0.05, SPOKEN_FIRST + " "), (0.03, "ఎక్స్-రే అదనం.")],
        )
        self.detector = OracleDetector(0.2)
        self.open_error: Exception | None = None
        self.verify = self._verify

    def _verify(self, header_line, clause, maps, session, *, caller_last_turn, language):
        self.clock.advance(0.0004)  # the verifier's own cost, so it shows in the total
        return verify_clause(
            header_line, clause, maps, session, caller_last_turn=caller_last_turn, language=language
        )

    async def open_asr(self, language) -> FakeAsr:
        if self.open_error is not None:
            raise self.open_error
        return self.asr

    def services(self) -> RunServices:
        return RunServices(
            clock=self.clock,
            pacer_factory=self._pacer,
            detector=self.detector,
            open_asr=self.open_asr,
            tts=self.tts,
            llm=self.llm,  # type: ignore[arg-type]
            prompt_source=PromptSource(MODE_IMPLICIT, "run", "m", catalog_items=2),
            guard=self.guard,
            maps=build_compiled_maps(),
            session_facts=build_session_facts(),
            header_validator=HeaderValidator(SCHEMA_DIR),
            verify=self.verify,
        )

    def _pacer(self) -> FramePacer:
        clock = self.clock

        async def wait_until(deadline: float) -> None:
            clock.now = max(clock.now, deadline)

        return FramePacer(wait_until=wait_until, clock=clock)

    def scheduled(self, turn_id: str = "0000-te-IN-price-none", warmup: bool = False) -> ScheduledTurn:
        return ScheduledTurn(turn=make_turn(turn_id), language=TE, clip=make_clip(), warmup=warmup)

    def run(self, scheduled: ScheduledTurn | None = None) -> dict:
        runner = TurnRunner(make_config(), self.services())
        return asyncio.run(runner.run_turn(scheduled or self.scheduled()))


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def test_stages_are_measured_on_one_clock_and_add_up(harness: Harness) -> None:
    record = harness.run()
    assert record["ok"], record["failure_detail"]
    stages = record["stages_ms"]
    # The oracle fires on the first frame boundary at least 200 ms after the voice ended.
    assert 200.0 <= stages["t_vad_ms"] < 220.0
    assert stages["t_asr_final_ms"] == pytest.approx(120.0)
    assert stages["t_llm_ttft_ms"] == pytest.approx(90.0)
    assert stages["t_header_ms"] == pytest.approx(90.0)
    assert stages["t_first_clause_ms"] == pytest.approx(140.0)
    assert stages["t_verify_ms"] == pytest.approx(0.4)
    assert stages["t_normalize_ms"] is None
    assert stages["t_tts_ttfb_ms"] == pytest.approx(150.0)
    assert stages["t_total_ms"] == pytest.approx(
        stages["t_vad_ms"]
        + stages["t_asr_final_ms"]
        + stages["t_first_clause_ms"]
        + stages["t_verify_ms"]
        + stages["t_tts_ttfb_ms"],
        abs=0.01,
    )


def test_speech_end_goes_to_the_asr_when_vad_stops(harness: Harness) -> None:
    record = harness.run()
    assert harness.asr.speech_started
    assert harness.asr.speech_end_at is not None
    assert record["timeline_ms"]["vad_stopped"] == pytest.approx(
        record["timeline_ms"]["turn_complete"], abs=0.01
    )


def test_the_llm_gets_the_transcript_and_the_verified_clause_reaches_tts(harness: Harness) -> None:
    record = harness.run()
    assert harness.llm.started_with == ["రూట్ కెనాల్ ధర ఎంత?"]
    assert harness.tts.spoken == [SPOKEN_FIRST]
    assert record["spoken_source"] == "llm_clause"
    assert record["verifier_outcome"] == "PASSED"
    assert record["first_clause_kind"] == "punctuation"
    assert record["header_compliant"] is True
    assert record["header_line"] == VALID_HEADER


def test_a_blocked_clause_speaks_the_safe_script_and_nothing_unverified(harness: Harness) -> None:
    harness.llm = FakeLlm(
        harness.clock,
        [
            (0.05, VALID_HEADER + "\n"),
            (0.05, "సాధారణ దంత సంప్రదింపు ఫీజు ₹900 మాత్రమే సార్."),
        ],
    )
    record = harness.run()
    assert record["ok"]
    assert record["verifier_outcome"] == "BLOCKED_PRICE"
    assert record["spoken_source"] == "safe_escalation_script"
    assert harness.tts.spoken == [safe_escalation_text(TE)]


def test_a_header_only_response_speaks_the_safe_script(harness: Harness) -> None:
    harness.llm = FakeLlm(harness.clock, [(0.05, VALID_HEADER + "\n")])
    record = harness.run()
    assert record["ok"]
    assert record["spoken_source"] == "safe_escalation_script"
    assert harness.tts.spoken == [safe_escalation_text(TE)]


def test_no_newline_within_512_bytes_blocks_the_clause(harness: Harness) -> None:
    harness.llm = FakeLlm(harness.clock, [(0.05, "x" * 600)])
    record = harness.run()
    assert record["ok"]
    assert record["verifier_outcome"] == "BLOCKED_HEADER_INVALID"
    assert record["header_too_long"] is True
    assert record["spoken_source"] == "safe_escalation_script"


def test_a_stream_without_any_newline_blocks_the_clause(harness: Harness) -> None:
    harness.llm = FakeLlm(harness.clock, [(0.05, '{"status":"VERIFIED"}')])
    record = harness.run()
    assert record["verifier_outcome"] == "BLOCKED_HEADER_INVALID"
    assert harness.tts.spoken == [safe_escalation_text(TE)]


def test_a_clause_found_only_at_stream_end_takes_the_last_chunk_time(harness: Harness) -> None:
    harness.llm = FakeLlm(harness.clock, [(0.05, VALID_HEADER + "\n"), (0.05, "ఫీజు ₹500 మాత్రమే")])
    record = harness.run()
    assert record["first_clause_kind"] == "end_of_stream"
    assert record["stages_ms"]["t_first_clause_ms"] == pytest.approx(100.0)


def test_asr_failure_never_reaches_the_llm_or_tts(harness: Harness) -> None:
    harness.asr = FakeAsr(harness.clock, wait_final_error="socket died")
    record = harness.run()
    assert not record["ok"]
    assert record["failed_stage"] == "asr_final"
    assert harness.llm.started_with == []
    assert harness.tts.spoken == []
    assert record["llm_billing"] == "not_billed"
    assert record["tts_billing"] == "not_billed"
    totals = harness.guard.totals()
    assert totals.open_reservations == 0


def test_an_empty_transcript_ends_the_turn(harness: Harness) -> None:
    harness.asr = FakeAsr(harness.clock, transcript="   ")
    record = harness.run()
    assert record["failed_stage"] == "asr_empty"
    assert harness.tts.spoken == []


def test_realtime_not_enabled_is_reported_and_costs_nothing_extra(harness: Harness) -> None:
    harness.open_error = AsrNotEnabled("beta denied")
    record = harness.run()
    assert record["failed_stage"] == "asr_not_enabled"
    assert record["failure_detail"] == "beta denied"
    assert record["llm_billing"] == "not_billed"
    assert harness.guard.totals().spike_total_inr == Decimal("0")


def test_llm_error_is_reported_and_billed_as_not_billed(harness: Harness) -> None:
    harness.llm = FakeLlm(harness.clock, [], status_code=429, error_text="too many", usage={})
    record = harness.run()
    assert not record["ok"]
    assert record["failed_stage"] == "llm"
    assert record["llm_billing"] == "not_billed"


def test_tts_error_is_reported_after_the_verifier_ran(harness: Harness) -> None:
    harness.tts = FakeTts(harness.clock, error="bad voice")
    record = harness.run()
    assert not record["ok"]
    assert record["failed_stage"] == "tts"
    assert record["verifier_outcome"] == "PASSED"
    assert record["tts_billing"] == "not_billed"


def test_every_reservation_is_closed_after_a_turn(harness: Harness) -> None:
    harness.run()
    totals = harness.guard.totals()
    assert totals.open_reservations == 0
    assert totals.spike_total_inr > 0


def test_asr_is_billed_on_the_session_end_seconds(harness: Harness) -> None:
    harness.asr.billed = 2.4
    record = harness.run()
    assert record["asr_billed_seconds"] == 2.4
    assert record["asr_billed_source"] == "session.end"
    # 3 whole seconds at the per-second rate.
    assert harness.guard.totals().spike_total_inr > 0


def test_asr_billing_falls_back_to_streamed_audio(harness: Harness) -> None:
    harness.asr.billed = None
    record = harness.run()
    assert record["asr_billed_source"] == "streamed audio"
    assert record["asr_billed_seconds"] > 0


def test_turn_detection_timeout_is_a_failure(harness: Harness) -> None:
    class NeverStops:
        name = "never"
        measures_turn_detection = False

        def begin_turn(self, voice_end_sample: int) -> None: ...

        async def on_frame(self, frame: bytes) -> list[DetectorEvent]:
            return []

        async def evaluate_turn(self) -> TurnVerdict:
            return TurnVerdict.COMPLETE

        def describe(self) -> dict:
            return {"name": self.name, "measures_turn_detection": False}

        async def close(self) -> None: ...

    harness.detector = NeverStops()
    record = harness.run()
    assert not record["ok"]
    assert record["failed_stage"] == "turn_detection_timeout"


def test_smart_turn_incomplete_then_fallback_is_recorded(harness: Harness) -> None:
    clock = harness.clock

    class IncompleteThenFallback:
        name = "fake"
        measures_turn_detection = True

        def __init__(self) -> None:
            self.frames = 0
            self.fired = False

        def begin_turn(self, voice_end_sample: int) -> None:
            self.voice_end = voice_end_sample

        async def on_frame(self, frame: bytes) -> list[DetectorEvent]:
            self.frames += 1
            if not self.fired and self.frames * 160 >= self.voice_end + 1600:
                self.fired = True
                return [DetectorEvent.VAD_STOPPED]
            if self.fired and self.frames * 160 >= self.voice_end + 8000:
                return [DetectorEvent.TURN_FALLBACK_COMPLETE]
            return []

        async def evaluate_turn(self) -> TurnVerdict:
            clock.advance(0.05)  # model inference
            return TurnVerdict.INCOMPLETE

        def describe(self) -> dict:
            return {"name": self.name, "measures_turn_detection": True}

        async def close(self) -> None: ...

    harness.detector = IncompleteThenFallback()
    record = harness.run()
    assert record["ok"]
    assert record["smart_turn_verdict"] == "incomplete"
    assert record["smart_turn_fallback_timeout"] is True
    assert record["smart_turn_inference_ms"] == pytest.approx(50.0)
    # One second of stream after the voice ended, on the absolute frame grid.
    assert 1000.0 <= record["stages_ms"]["t_vad_ms"] < 1080.0
    # The ASR got its end-of-speech signal at VAD stop, long before the fallback.
    assert record["timeline_ms"]["vad_stopped"] < 220.0


class PauseThenFinish:
    """A caller who pauses inside the sentence: Smart Turn says incomplete, they carry on, then finish."""

    name = "fake"
    measures_turn_detection = True

    def __init__(
        self, clock: VirtualClock, verdicts: list[TurnVerdict], *, fallback_after: int | None = None
    ):
        self.clock = clock
        self.verdicts = list(verdicts)
        self.fallback_after = fallback_after
        self.frames = 0
        self.evaluations = 0
        self.last_probability = 0.42

    def begin_turn(self, voice_end_sample: int) -> None:
        self.frames = 0

    async def on_frame(self, frame: bytes) -> list[DetectorEvent]:
        self.frames += 1
        if self.frames == 2:
            return [DetectorEvent.SPEECH_STARTED]
        if self.frames == 10:
            return [DetectorEvent.VAD_STOPPED]
        if self.frames == 15:
            return [DetectorEvent.SPEECH_STARTED]
        if self.frames == 30:
            return [DetectorEvent.VAD_STOPPED]
        if self.fallback_after is not None and self.frames == self.fallback_after:
            return [DetectorEvent.TURN_FALLBACK_COMPLETE]
        return []

    async def evaluate_turn(self) -> TurnVerdict:
        self.clock.advance(0.05)
        self.evaluations += 1
        return self.verdicts.pop(0)

    def describe(self) -> dict:
        return {"name": self.name, "measures_turn_detection": True}

    async def close(self) -> None: ...


def test_smart_turn_is_asked_again_when_the_caller_resumes(harness: Harness) -> None:
    detector = PauseThenFinish(harness.clock, [TurnVerdict.INCOMPLETE, TurnVerdict.COMPLETE])
    harness.detector = detector
    harness.asr.segment_finals = ["రూట్ కెనాల్", "ధర ఎంత?"]
    record = harness.run()
    assert record["ok"], record["failure_detail"]
    assert detector.evaluations == 2
    assert record["vad_stop_count"] == 2
    assert record["smart_turn_verdict"] == "complete"
    assert record["smart_turn_fallback_timeout"] is False
    assert record["smart_turn_probability"] == pytest.approx(0.42)
    timeline = record["timeline_ms"]
    assert timeline["first_vad_stopped"] < timeline["vad_stopped"]


def test_each_stretch_of_speech_is_its_own_asr_segment(harness: Harness) -> None:
    harness.detector = PauseThenFinish(harness.clock, [TurnVerdict.INCOMPLETE, TurnVerdict.COMPLETE])
    harness.asr.segment_finals = ["రూట్ కెనాల్", "ధర ఎంత?"]
    record = harness.run()
    assert harness.asr.speech_starts == 2
    assert harness.asr.speech_ends == 2
    assert record["asr_segments"] == 2
    assert record["asr_finals_missing"] == 0
    assert record["transcript"] == "రూట్ కెనాల్ ధర ఎంత?"
    assert harness.llm.started_with == ["రూట్ కెనాల్ ధర ఎంత?"]


def test_the_turn_waits_for_the_last_segments_final(harness: Harness) -> None:
    harness.detector = PauseThenFinish(harness.clock, [TurnVerdict.INCOMPLETE, TurnVerdict.COMPLETE])
    harness.asr.segment_finals = ["రూట్ కెనాల్", "ధర ఎంత?"]
    record = harness.run()
    # Two finals of 120 ms each are collected in turn after the turn completes.
    assert record["stages_ms"]["t_asr_final_ms"] == pytest.approx(240.0, abs=0.5)
    assert harness.asr.final_timeouts[0] == 8.0
    assert harness.asr.final_timeouts[1] < 8.0


def test_a_later_segment_without_a_final_does_not_fail_the_turn(harness: Harness) -> None:
    harness.detector = PauseThenFinish(harness.clock, [TurnVerdict.INCOMPLETE, TurnVerdict.COMPLETE])
    harness.asr.segment_finals = ["రూట్ కెనాల్", None]
    record = harness.run()
    assert record["ok"], record["failure_detail"]
    assert record["asr_finals_missing"] == 1
    assert harness.llm.started_with == ["రూట్ కెనాల్"]


def test_a_missing_first_final_fails_the_turn(harness: Harness) -> None:
    harness.detector = PauseThenFinish(harness.clock, [TurnVerdict.INCOMPLETE, TurnVerdict.COMPLETE])
    harness.asr.segment_finals = [None, "ధర ఎంత?"]
    record = harness.run()
    assert not record["ok"]
    assert record["failed_stage"] == "asr_final"


def test_fallback_after_a_resumed_caller_stops_again(harness: Harness) -> None:
    detector = PauseThenFinish(
        harness.clock, [TurnVerdict.INCOMPLETE, TurnVerdict.INCOMPLETE], fallback_after=40
    )
    harness.detector = detector
    harness.asr.segment_finals = ["రూట్ కెనాల్", "ధర ఎంత?"]
    record = harness.run()
    assert record["ok"], record["failure_detail"]
    assert detector.evaluations == 2
    assert record["smart_turn_fallback_timeout"] is True
    assert harness.asr.speech_ends == 2


def test_a_second_stop_does_not_end_the_segment_twice(harness: Harness) -> None:
    class StopsWithoutResuming(PauseThenFinish):
        async def on_frame(self, frame: bytes) -> list[DetectorEvent]:
            self.frames += 1
            if self.frames == 10 or self.frames == 20:
                return [DetectorEvent.VAD_STOPPED]
            return []

    harness.detector = StopsWithoutResuming(harness.clock, [TurnVerdict.INCOMPLETE, TurnVerdict.COMPLETE])
    record = harness.run()
    assert harness.asr.speech_ends == 1
    assert record["asr_segments"] == 1


def test_records_say_which_harness_made_them(harness: Harness) -> None:
    assert harness.run()["harness_revision"] == "smart_turn_at_every_vad_stop"


def test_a_spend_refusal_stops_the_run_and_keeps_what_was_measured(harness: Harness, tmp_path: Path) -> None:
    runner = TurnRunner(make_config(), harness.services())
    turns = [harness.scheduled(f"{i:04d}-te-IN-price-none") for i in range(5)]

    async def fake_sleep(seconds: float) -> None:
        return None

    calls = 0
    original = harness.guard.reserve

    def reserve_with_limit(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls > 3:
            raise spend_guard.SpendLimitExceeded("limit reached")
        return original(*args, **kwargs)

    harness.guard.reserve = reserve_with_limit  # type: ignore[method-assign]
    run = asyncio.run(
        run_interleaved(
            [runner],
            turns,
            run_id="run1",
            results_dir=tmp_path,
            gap_seconds=0.0,
            connect_every=0,
            connect_hosts=[],
            sleep=fake_sleep,
        )
    )
    assert run.stopped_reason is not None
    assert len(run.results[0].records) == 1


def test_results_are_written_as_jsonl_as_they_finish(harness: Harness, tmp_path: Path) -> None:
    runner = TurnRunner(make_config(), harness.services())
    turns = [harness.scheduled(f"{i:04d}-te-IN-price-none") for i in range(3)]
    sleeps: list[float] = []
    connect_calls: list[str] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    def fake_connect(host: str):
        import connect_time

        connect_calls.append(host)
        return connect_time.ConnectSample("t", 1.0, 5.0, 10.0, 15.0, "1.2.3.4", "TLSv1.3", None)

    run = asyncio.run(
        run_interleaved(
            [runner],
            turns,
            run_id="run2",
            results_dir=tmp_path,
            gap_seconds=1.5,
            connect_every=1,
            connect_hosts=["host-a", "host-b"],
            sleep=fake_sleep,
            measure_connect=fake_connect,
            machine_snapshot=lambda: {"cpu_percent": 1.0},
        )
    )
    assert run.stopped_reason is None
    lines = run.results[0].turns_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3
    assert json.loads(lines[0])["turn_id"] == "0000-te-IN-price-none"
    assert sleeps == [1.5, 1.5, 1.5]
    assert connect_calls == ["host-a", "host-b"] * 3
    assert run.machine_snapshots == [{"cpu_percent": 1.0}] * 3
    assert len(run.connect_samples["host-a"]) == 3


def test_models_alternate_turn_by_turn_in_one_run(tmp_path: Path) -> None:
    """Two LLM models take alternating turns, so neither is measured in a different time window."""

    def make_runner(harness: Harness, model: str) -> TurnRunner:
        config = RunConfig(
            config_id=f"cfg-{model}",
            detector="oracle_fixed_silence",
            vad_stop_secs=0.2,
            asr_endpoint="realtime",
            asr_model="saaras:v3-realtime",
            asr_chunk_ms=20,
            llm_model=model,
            cache_mode="implicit",
            tts_vendor=VENDOR_SARVAM,
        )
        return TurnRunner(config, harness.services())

    harness_a = Harness(tmp_path / "a")
    harness_b = Harness(tmp_path / "b")
    # Both runners must share the clock so turns interleave on one timeline.
    harness_b.clock = harness_a.clock
    harness_b.asr = FakeAsr(harness_a.clock, transcript="రూట్ కెనాల్ ధర ఎంత?")
    harness_b.tts = FakeTts(harness_a.clock)
    harness_b.llm = FakeLlm(
        harness_a.clock, [(0.09, VALID_HEADER + "\n"), (0.05, SPOKEN_FIRST + " "), (0.03, "ఇంకా.")]
    )
    harness_b.detector = harness_a.detector
    runners = [
        make_runner(harness_a, "gemini-3.5-flash-lite"),
        make_runner(harness_b, "gemini-3.5-flash"),
    ]

    async def fake_sleep(seconds: float) -> None:
        return None

    turns = [harness_a.scheduled(f"{i:04d}-te-IN-price-none") for i in range(4)]
    run = asyncio.run(
        run_interleaved(
            runners,
            turns,
            run_id="run3",
            results_dir=tmp_path,
            gap_seconds=0.0,
            connect_every=0,
            connect_hosts=[],
            sleep=fake_sleep,
        )
    )
    assert [record["turn_id"] for record in run.results[0].records] == [
        "0000-te-IN-price-none",
        "0002-te-IN-price-none",
    ]
    assert [record["turn_id"] for record in run.results[1].records] == [
        "0001-te-IN-price-none",
        "0003-te-IN-price-none",
    ]
    assert run.results[0].records[0]["config"]["llm_model"] == "gemini-3.5-flash-lite"
    assert run.results[1].records[0]["config"]["llm_model"] == "gemini-3.5-flash"
    assert all(record["ok"] for result in run.results for record in result.records)
    assert run.results[0].turns_path != run.results[1].turns_path


def test_asr_ledger_rows_use_the_right_model(harness: Harness, tmp_path: Path) -> None:
    harness.asr.model = "saaras:v3-realtime"
    harness.run()
    ledger = (tmp_path / "ledger.csv").read_text(encoding="utf-8")
    assert "saaras:v3-realtime" in ledger
    assert UNIT_AUDIO_SECONDS in ledger
    assert "bulbul:v4-flash" in ledger


def test_generic_asr_error_during_streaming_is_recorded(harness: Harness) -> None:
    class ExplodingAsr(FakeAsr):
        async def send_audio(self, frame: bytes) -> None:
            raise AsrError("connection lost")

    harness.asr = ExplodingAsr(harness.clock)
    record = harness.run()
    assert not record["ok"]
    assert record["failed_stage"] == "vendor_error"
    assert harness.guard.totals().open_reservations == 0
