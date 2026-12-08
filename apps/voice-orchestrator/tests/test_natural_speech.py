"""The agent speaks like a person: no gaps between sentences, no pause on a cough, a persona and a
reason for calling, and no "our team will call you back" when it cannot answer."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from call_session import (
    _BARGE_IN_CONFIRM_MS,
    _FRAME_MS,
    _TTS_FRAME_BYTES,
    CallSession,
    CallSettings,
    EngineOptions,
    _says_words,
    _voice_refused,
)
from pipeline.fact_list import read_fact_list
from tenant_facts import build_playground_facts, tenant_facts
from voice_loop import _SAY_AGAIN, _WILL_CONFIRM, TurnTrace, VoiceLoop

from arohha_contracts.providers import (
    LlmStreamEvent,
    LlmStreamFinished,
    LlmStreamRequest,
    LlmTextDelta,
    LlmUsage,
    ProviderUnavailableError,
    TtsAudioChunk,
    TtsSessionClosed,
    TtsUtteranceDone,
)

FACTS_PATH = Path(__file__).resolve().parents[3] / "tenants" / "arohha" / "facts.toml"


def _facts(**kwargs: Any) -> Any:
    compiled = read_fact_list(FACTS_PATH)
    return tenant_facts(
        compiled.tenant.slug,
        uuid.uuid4(),
        compiled.maps_document(str(uuid.uuid4()), 1),
        compiled.canonical_json,
        compiled.prompt_prefix,
        guardrail_mode="CONVERSATIONAL_GROUNDED",
        **kwargs,
    )


class _FakeVoice:
    """A voice socket that answers each sentence with two chunks of audio, quickly."""

    def __init__(self, log: list[tuple[str, str, float]]) -> None:
        self._log = log
        self._events: asyncio.Queue[Any] = asyncio.Queue()
        self.closed = False
        self.characters_sent = 0

    async def send_text(self, text: str) -> None:
        self._log.append(("sent", text, time.perf_counter()))
        self._text = text

    async def flush(self) -> None:
        chunk = bytes(_TTS_FRAME_BYTES * 3)
        for sequence in range(2):
            self._events.put_nowait(TtsAudioChunk("u", sequence, chunk, 24000, "linear16"))
        self._events.put_nowait(TtsUtteranceDone("u", len(self._text), 120))

    async def events(self) -> AsyncIterator[Any]:
        while True:
            await asyncio.sleep(0.005)
            yield await self._events.get()

    async def ping(self) -> None:
        return None

    async def aclose(self) -> None:
        self.closed = True


class _FakeVoices:
    adapter_name = "fake_tts"

    def __init__(self) -> None:
        self.log: list[tuple[str, str, float]] = []

    async def open_session(self, config: Any) -> _FakeVoice:
        del config
        return _FakeVoice(self.log)


def _session(facts: Any, tts: Any = None, direction: str = "WEBRTC_SIM") -> CallSession:
    return CallSession(
        CallSettings(
            livekit_url="ws://127.0.0.1:7880",
            token="t",
            room_name="r",
            engine=EngineOptions(llm_model="gemini-3.5-flash"),
            max_seconds=60.0,
            direction=direction,
        ),
        facts,
        llm=None,  # type: ignore[arg-type]
        asr=None,  # type: ignore[arg-type]
        tts=tts,
    )


async def test_the_next_sentence_is_synthesized_while_the_one_before_plays() -> None:
    from call_session import _AnswerSpeech

    voices = _FakeVoices()
    session = _session(_facts(), tts=voices)
    played: list[tuple[int, float]] = []

    async def play(pcm: bytes) -> None:
        played.append((len(pcm), time.perf_counter()))
        await asyncio.sleep(_FRAME_MS / 1000)  # real time: one frame takes one frame to play

    async def show(*_: Any, **__: Any) -> None:
        return None

    session._play = play  # type: ignore[method-assign]
    session._show = show  # type: ignore[method-assign]
    trace = TurnTrace()
    speech = _AnswerSpeech(session, 1, trace)
    speech.add("సరే అండి,", "te-IN", "FREE_TEXT")
    speech.add("Complete Health Checkup కి ఒక గంట పడుతుంది.", "te-IN", "FREE_TEXT")
    await speech.done()

    sent = [entry for entry in voices.log if entry[0] == "sent"]
    assert [text for _, text, _ in sent] == ["సరే అండి,", "Complete Health Checkup కి ఒక గంట పడుతుంది."]
    first_sentence_last_frame = played[5][1]  # six frames per sentence
    assert sent[1][2] < first_sentence_last_frame, "the second sentence waited for the first to finish"
    assert len(played) == 12
    assert trace.spoken == ["సరే అండి,", "Complete Health Checkup కి ఒక గంట పడుతుంది."]


class _RefusedVoice(_FakeVoice):
    """A cloned voice whose sample the vendor no longer accepts: every sentence is refused."""

    async def flush(self) -> None:
        self._events.put_nowait(
            TtsSessionClosed(422, "400: ref_audio exceeds the 15 second limit (17.9s sent)")
        )


class _RefusedVoices(_FakeVoices):
    async def open_session(self, config: Any) -> _RefusedVoice:
        del config
        return _RefusedVoice(self.log)


async def test_a_voice_the_vendor_refuses_gives_way_to_the_standard_voice_of_the_same_gender() -> None:
    from call_session import _AnswerSpeech

    clone, standard = _RefusedVoices(), _FakeVoices()
    session = CallSession(
        CallSettings(
            livekit_url="ws://127.0.0.1:7880",
            token="t",
            room_name="r",
            engine=EngineOptions(
                llm_model="gemini-3.5-flash",
                tts_engine="sarvam_clone",
                voices=dict.fromkeys(("te-IN", "hi-IN", "en-IN"), "clone-1"),
                unified_voice=True,
            ),
            max_seconds=60.0,
        ),
        _facts(agent_gender="male"),
        llm=None,  # type: ignore[arg-type]
        asr=None,  # type: ignore[arg-type]
        tts=clone,  # type: ignore[arg-type]
        fallback_tts=standard,  # type: ignore[arg-type]
    )
    played: list[int] = []

    async def play(pcm: bytes) -> None:
        played.append(len(pcm))

    async def show(*_: Any, **__: Any) -> None:
        return None

    session._play = play  # type: ignore[method-assign]
    session._show = show  # type: ignore[method-assign]
    trace = TurnTrace()
    speech = _AnswerSpeech(session, 1, trace)
    speech.add("నమస్కారం అండి.", "te-IN", "FREE_TEXT")
    await speech.done()

    # The caller hears the greeting, in the server's own male Telugu voice.
    assert len(played) == 6
    assert trace.spoken == ["నమస్కారం అండి."]
    assert [text for kind, text, _ in standard.log if kind == "sent"] == ["నమస్కారం అండి."]
    assert session._engine.tts_engine == "sarvam"
    assert session._engine.voices["te-IN"] == "tarun_te_narration"
    # A refusal is a 4xx or Sarvam's 4000; a rate limit or a dropped line is not.
    assert _voice_refused(422)
    assert _voice_refused(4000)
    assert not _voice_refused(429)
    assert not _voice_refused(1006)


async def test_a_short_sound_over_the_agent_does_not_pause_it() -> None:
    session = _session(_facts())
    session._speaking = True
    frames_needed = _BARGE_IN_CONFIRM_MS // _FRAME_MS

    # A cough: a few frames of sound, then quiet.
    session._overlap_at = time.perf_counter()
    for _ in range(frames_needed // 3):
        session._confirm_overlap(True)
    for _ in range(frames_needed * 2):
        session._confirm_overlap(False)
    assert session._held_at is None

    # The caller keeps talking: the voice is held.
    session._overlap_at = time.perf_counter()
    session._overlap_speech_ms = 0
    for _ in range(frames_needed - 1):
        session._confirm_overlap(True)
    assert session._held_at is None
    session._confirm_overlap(True)
    assert session._held_at is not None

    assert _says_words("ఆగండి ఒక్క నిమిషం")
    assert not _says_words("hmm")
    assert not _says_words("ok")


async def test_a_browser_test_of_a_calling_role_opens_as_the_caller() -> None:
    assert _session(_facts(agent_role="OUTBOUND_SALES"))._agent_placed_call
    assert not _session(_facts(agent_role="INBOUND_RECEPTIONIST"))._agent_placed_call
    assert _session(_facts(agent_role="INBOUND_RECEPTIONIST"), direction="OUTBOUND")._agent_placed_call


class _FailingLlm:
    async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
        del request
        raise ProviderUnavailableError("Vertex stalled")
        yield  # pragma: no cover


class _MadeUpPriceLlm:
    def __init__(self) -> None:
        self.calls = 0

    async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
        del request
        self.calls += 1
        yield LlmTextDelta("The premium plan is 4999 rupees a month. ")
        yield LlmStreamFinished("STOP", LlmUsage(10, 0, 10, 0, 20), "gemini-3.5-flash", f"c{self.calls}")


class _OpeningThenMadeUpPriceLlm:
    """Says "Sure," and then a price the facts do not hold; the repair gives a real one."""

    def __init__(self) -> None:
        self.requests: list[LlmStreamRequest] = []

    async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
        self.requests.append(request)
        if len(self.requests) == 1:
            yield LlmTextDelta("Sure, ")
            yield LlmTextDelta("it is just 4999 rupees for you. ")
        else:
            yield LlmTextDelta("It is just 6 rupees per minute. ")
        yield LlmStreamFinished("STOP", LlmUsage(10, 0, 10, 0, 20), "gemini-3.5-flash", "r")


class _OpeningPhraseLlm:
    async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
        del request
        yield LlmTextDelta("Sure, ")
        yield LlmTextDelta("we can set that up for you this evening. ")
        yield LlmStreamFinished("STOP", LlmUsage(10, 0, 10, 0, 20), "gemini-3.5-flash", "o1")


async def test_no_answer_never_turns_into_a_callback_promise() -> None:
    facts = _facts(agent_role="OUTBOUND_SALES")

    failed = VoiceLoop(facts, _FailingLlm(), "gemini-3.5-flash")  # type: ignore[arg-type]
    trace = TurnTrace()
    parts = [p async for p in failed.answer("How much is it?", "te-IN", trace)]
    assert [c for p in parts for c in p.clauses] == [_SAY_AGAIN["te-IN"]]
    assert trace.escalated is False
    assert "LLM_FAILED" in trace.reasons

    llm = _MadeUpPriceLlm()
    guarded = VoiceLoop(facts, llm, "gemini-3.5-flash")  # type: ignore[arg-type]
    trace = TurnTrace()
    parts = [p async for p in guarded.answer("What does the premium plan cost?", "en-IN", trace)]
    spoken = " ".join(c for p in parts for c in p.clauses)
    assert llm.calls == 2  # the draft and one repair
    assert spoken == _WILL_CONFIRM["en-IN"]
    assert "4999" not in spoken
    assert "team" not in spoken.lower()
    assert trace.escalated is True  # the owner sees the question in Needs you

    opening = VoiceLoop(facts, _OpeningPhraseLlm(), "gemini-3.5-flash")  # type: ignore[arg-type]
    parts = [p async for p in opening.answer("Can you book it?", "en-IN", TurnTrace())]
    assert [p.clauses for p in parts] == [("Sure,",), ("we can set that up for you this evening.",)]

    # "Sure," has been said when the made-up price is caught: the answer is still repaired, and
    # the model is told not to say "Sure," again.
    repaired_llm = _OpeningThenMadeUpPriceLlm()
    repaired = VoiceLoop(facts, repaired_llm, "gemini-3.5-flash")  # type: ignore[arg-type]
    trace = TurnTrace()
    parts = [p async for p in repaired.answer("How much is it?", "en-IN", trace)]
    assert [c for p in parts for c in p.clauses] == ["Sure,", "It is just 6 rupees per minute."]
    assert "already said 'Sure,'" in repaired_llm.requests[1].contents[-1].text
    assert trace.escalated is False


async def test_an_answer_the_caller_never_heard_leaves_no_trace_in_the_history() -> None:
    loop = VoiceLoop(_facts(), _OpeningPhraseLlm(), "gemini-3.5-flash")  # type: ignore[arg-type]
    mark = loop.history_mark()
    trace = TurnTrace()
    _ = [p async for p in loop.answer("Can you book it?", "en-IN", trace)]
    assert len(loop._history) == len(mark) + 2
    loop.forget(since=mark)
    assert tuple(loop._history) == mark

    _ = [p async for p in loop.answer("Can you book it?", "en-IN", trace)]
    trace.spoken = ["Sure,"]
    loop.interrupted("Can you book it?", "en-IN", trace, since=mark)
    assert [entry.text for entry in loop._history][-1] == "Sure,"
    assert len(loop._history) == len(mark) + 2


def test_the_voice_lab_gives_the_agent_a_persona_and_a_reason_to_call() -> None:
    facts = build_playground_facts(
        {
            "brand_name": "Arohha Health Clinic",
            "persona_name": "Kavya",
            "persona_description": "Kavya runs the front desk and talks like someone you already know.",
            "agent_role": "OUTBOUND_SALES",
            "call_purpose": "Remind them about their yearly health check and book a slot.",
            "items_text": "Complete Health Checkup | 1499 | 60",
        }
    )
    prompt = facts.system_instruction
    assert "WHO YOU ARE" in prompt
    assert "talks like someone you already know" in prompt
    assert "WHY YOU ARE CALLING" in prompt
    assert "yearly health check" in prompt
    assert "₹1499" in prompt
    # Nothing in the brief invites a "someone will call you back" answer.
    assert "Callback SLA" not in prompt
    assert "offer team follow-up" not in prompt
    greeting, _ = facts.greeting(outbound=True)
    assert "Kavya" in greeting
