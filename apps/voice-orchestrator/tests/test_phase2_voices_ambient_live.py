"""Phase 2 verification: Sarvam v3 multilingual voices, ElevenLabs TTS, ambient mixer, & Gemini Live."""

from __future__ import annotations

import array
import asyncio
import base64
from pathlib import Path
from typing import Any

import pytest
from call_session import EngineOptions
from engines import TTS_ENGINES, Engines
from pipeline.ambient_mixer import (
    AMBIENT_PRESETS,
    AMBIENT_VOLUME_MAX,
    AmbientAudioMixer,
    mix_pcm16,
)
from providers.elevenlabs import ElevenLabsTts, ElevenLabsTtsSession
from providers.gemini_live import (
    GEMINI_LIVE_WS_URL,
    GeminiLiveAudioChunk,
    GeminiLiveClient,
    GeminiLiveConfig,
    GeminiLiveInputTranscript,
    GeminiLiveInterrupted,
    GeminiLiveOutputTranscript,
    GeminiLiveToolCall,
    GeminiLiveTurnComplete,
    GeminiLiveUsage,
    build_setup_payload,
    parse_server_message,
)
from providers.sarvam import SarvamBulbulTts
from providers.sarvam_voices import SARVAM_V3_VOICES
from tenant_facts import engine_options_from_profile

from arohha_contracts.provider_gate import resolve_app_providers
from arohha_contracts.providers import (
    ELEVENLABS_TTS_MODEL,
    GEMINI_LIVE_DEFAULT_MODEL,
    SARVAM_TTS_MODEL,
    SARVAM_TTS_V3_MODEL,
    VERTEX_INDIA_LOCATION,
    DataResidency,
    ProviderRejectedError,
    TtsAudioChunk,
    TtsSessionConfig,
    TtsUtteranceDone,
)


class _FakeWs:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.close_code = 1000

    async def send_str(self, data: str) -> None:
        import json

        self.sent.append(json.loads(data))

    async def ping(self) -> None:
        return None

    async def close(self) -> None:
        return None

    def __aiter__(self) -> Any:
        return self

    async def __anext__(self) -> Any:
        await asyncio.sleep(3600)
        raise StopAsyncIteration


def test_sarvam_v3_voices_catalogue_and_engines() -> None:
    assert len(SARVAM_V3_VOICES) >= 30
    assert "sarvam_v3" in TTS_ENGINES
    assert "elevenlabs" in TTS_ENGINES
    assert TTS_ENGINES["sarvam_v3"].model == SARVAM_TTS_V3_MODEL
    assert TTS_ENGINES["sarvam_v3"].india is True

    providers = resolve_app_providers(
        "voice-orchestrator", environ={"APP_ENV": "development", "ALLOW_MOCK_PROVIDERS": "true"}
    )
    engines = Engines(providers)
    voices_v3 = asyncio.run(engines._voices("sarvam_v3"))
    assert set(voices_v3) == {"te-IN", "hi-IN", "en-IN"}
    assert len(voices_v3["te-IN"]) >= 30
    assert [v["id"] for v in voices_v3["te-IN"]] == [v["id"] for v in voices_v3["hi-IN"]]


async def test_sarvam_tts_accepts_v3_and_v4_models(monkeypatch: pytest.MonkeyPatch) -> None:
    tts = SarvamBulbulTts("synthetic-key")
    ws = _FakeWs()

    async def fake_connect(*_args: Any, **_kwargs: Any) -> _FakeWs:
        return ws

    monkeypatch.setattr(tts, "_connect", fake_connect)

    sess_v3 = await tts.open_session(
        TtsSessionConfig(
            model=SARVAM_TTS_V3_MODEL,
            language_code="te-IN",
            speaker="priya",
            sample_rate_hz=24000,
            codec="linear16",
        )
    )
    assert ws.sent[-1]["data"]["model"] == SARVAM_TTS_V3_MODEL
    assert ws.sent[-1]["data"]["target_language_code"] == "te-IN"
    await sess_v3.aclose()

    sess_v4 = await tts.open_session(
        TtsSessionConfig(
            model=SARVAM_TTS_MODEL,
            language_code="te-IN",
            speaker="kavitha_te_conversation",
            sample_rate_hz=24000,
            codec="linear16",
        )
    )
    assert ws.sent[-1]["data"]["model"] == SARVAM_TTS_MODEL
    assert "target_language_code" not in ws.sent[-1]["data"]
    await sess_v4.aclose()

    with pytest.raises(ProviderRejectedError):
        await tts.open_session(
            TtsSessionConfig(
                model="bulbul:v99-unknown",
                language_code="te-IN",
                speaker="priya",
                sample_rate_hz=24000,
                codec="linear16",
            )
        )


def test_elevenlabs_tts_voices_and_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    tts = ElevenLabsTts.from_environ({"ELEVENLABS_API_KEY": "el-synthetic"})
    assert tts.residency is DataResidency.UNVERIFIED_OUTSIDE_INDIA
    assert tts.failover_eligible is False

    class _FakeResp:
        def __init__(self, status: int, json_body: Any = None, chunks: list[bytes] | None = None) -> None:
            self.status = status
            self._json = json_body
            self._chunks = chunks or []
            self.content = self

        async def __aenter__(self) -> _FakeResp:
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def json(self) -> Any:
            return self._json

        async def iter_chunked(self, _size: int) -> Any:
            for c in self._chunks:
                yield c

    class _FakeHttp:
        closed = False

        def get(self, *_args: Any, **_kwargs: Any) -> _FakeResp:
            return _FakeResp(
                200,
                json_body={
                    "voices": [
                        {"voice_id": "lib-1", "name": "Rachel", "category": "premade"},
                        {"voice_id": "clone-1", "name": "Founder Voice", "category": "cloned"},
                    ]
                },
            )

        def post(self, *_args: Any, **_kwargs: Any) -> _FakeResp:
            pcm = (b"\x10\x00" * 480) + (b"\x20\x00" * 480)
            return _FakeResp(200, chunks=[pcm[:513], pcm[513:]])

        async def close(self) -> None:
            return None

    fake_http = _FakeHttp()
    monkeypatch.setattr(tts, "_session", lambda: fake_http)

    async def _run() -> None:
        listed = await tts.voices()
        assert listed["te-IN"][0]["id"] == "clone-1"
        assert listed["te-IN"][0]["note"] == "your clone"
        assert listed["hi-IN"][0]["id"] == "clone-1"
        assert listed["en-IN"][0]["id"] == "clone-1"

        session: ElevenLabsTtsSession = await tts.open_session(
            TtsSessionConfig(
                model=ELEVENLABS_TTS_MODEL,
                language_code="te-IN",
                speaker="clone-1",
                sample_rate_hz=24000,
                codec="linear16",
                pace=1.05,
            )
        )
        await session.send_text("నమస్కారం అండి.")
        await session.flush()
        chunks: list[TtsAudioChunk] = []
        done: TtsUtteranceDone | None = None
        async for ev in session.events():
            if isinstance(ev, TtsAudioChunk):
                chunks.append(ev)
            elif isinstance(ev, TtsUtteranceDone):
                done = ev
                break
        assert chunks
        assert sum(len(c.audio) for c in chunks) == 1920
        assert done is not None
        assert done.audio_ms == 40
        await session.aclose()

    asyncio.run(_run())


def test_ambient_audio_mixer_presets_clamping_and_loop() -> None:
    silent = AmbientAudioMixer("NONE", 0.1)
    assert silent.enabled is False
    assert silent.next_frame() == bytes(960)

    for preset in ("OFFICE_AMBIENCE", "OFFICE_TYPING", "CALL_CENTER_SOFT"):
        assert preset in AMBIENT_PRESETS
        mixer = AmbientAudioMixer(preset, 0.10, sample_rate=24000, frame_ms=20)
        assert mixer.enabled is True
        frame = mixer.next_frame()
        assert len(frame) == 960
        samples = array.array("h")
        samples.frombytes(frame)
        assert any(s != 0 for s in samples)

        mixed_buf = mixer.mix_buffer(b"\x00\x00" * 480)
        assert len(mixed_buf) > 960
        assert len(mixed_buf) % 2 == 0

    clamped = AmbientAudioMixer("OFFICE_AMBIENCE", 99.0)
    assert clamped.volume == AMBIENT_VOLUME_MAX

    # Overflow clamping in mix_pcm16
    hi = array.array("h", [30000, -30000]).tobytes()
    add = array.array("h", [10000, -10000]).tobytes()
    out = array.array("h")
    out.frombytes(mix_pcm16(hi, add))
    assert list(out) == [32767, -32768]


def test_engine_options_unlocked_tts_unified_voice_ambient_and_live() -> None:
    for eng in ("sarvam", "sarvam_v3", "cartesia", "elevenlabs"):
        opts = engine_options_from_profile(
            {
                "tts_engine": eng,
                "unified_voice": True,
                "ambient_sound": "OFFICE_TYPING",
                "ambient_volume": 0.12,
                "call_mode": "GEMINI_LIVE",
                "gemini_live_voice": "Kore",
                "voices": {"te-IN": "v-te", "hi-IN": "v-hi", "en-IN": "v-en"},
            },
            default_llm_model="gemini-3.5-flash",
            primary_language="te-IN",
        )
        assert opts.tts_engine == eng
        assert opts.unified_voice is True
        assert opts.voices == {"te-IN": "v-te", "hi-IN": "v-te", "en-IN": "v-te"}
        assert opts.ambient_sound == "OFFICE_TYPING"
        assert opts.ambient_volume == 0.12
        assert opts.call_mode == "GEMINI_LIVE"
        assert opts.gemini_live_voice == "Kore"
        serialized = opts.as_json()
        assert serialized["call_mode"] == "GEMINI_LIVE"
        assert serialized["ambient_sound"] == "OFFICE_TYPING"

    fallback = engine_options_from_profile(
        {"tts_engine": "unsupported_vendor", "ambient_sound": "BOGUS"},
        default_llm_model="gemini-3.5-flash",
    )
    assert fallback.tts_engine == "sarvam"
    assert fallback.ambient_sound == "NONE"

    with pytest.raises(ValueError, match="ambient_volume"):
        EngineOptions(llm_model="gemini-3.5-flash", ambient_volume=0.9)


def test_gemini_live_asia_south1_protocol(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert GEMINI_LIVE_WS_URL.startswith(f"wss://{VERTEX_INDIA_LOCATION}-aiplatform.googleapis.com/")
    assert GeminiLiveClient.residency.fget is not None  # type: ignore[attr-defined]

    setup = build_setup_payload(
        "test-proj",
        GeminiLiveConfig(
            model=GEMINI_LIVE_DEFAULT_MODEL,
            voice_name="Aoede",
            system_instruction="Help caller cleanly.",
            tool_declarations=({"name": "book_appointment", "description": "Book slot"},),
        ),
    )
    assert setup["setup"]["model"] == (
        f"projects/test-proj/locations/{VERTEX_INDIA_LOCATION}/publishers/google/models/{GEMINI_LIVE_DEFAULT_MODEL}"
    )
    assert (
        setup["setup"]["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"]
        == "Aoede"
    )
    assert setup["setup"]["tools"][0]["functionDeclarations"][0]["name"] == "book_appointment"

    pcm_b64 = base64.b64encode(b"\x01\x00\x02\x00").decode("ascii")
    events = parse_server_message(
        {
            "serverContent": {
                "interrupted": True,
                "turnComplete": True,
                "inputTranscription": {"text": "ధర ఎంత?"},
                "outputTranscription": {"text": "₹500 అండి."},
                "modelTurn": {
                    "parts": [{"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": pcm_b64}}]
                },
            },
            "toolCall": {
                "functionCalls": [{"id": "c1", "name": "book_appointment", "args": {"customer_name": "Ravi"}}]
            },
            "usageMetadata": {"promptTokenCount": 120, "responseTokenCount": 45},
        }
    )
    assert any(isinstance(e, GeminiLiveInterrupted) for e in events)
    assert any(isinstance(e, GeminiLiveTurnComplete) for e in events)
    assert any(isinstance(e, GeminiLiveInputTranscript) and e.text == "ధర ఎంత?" for e in events)
    assert any(isinstance(e, GeminiLiveOutputTranscript) and e.text == "₹500 అండి." for e in events)
    assert any(isinstance(e, GeminiLiveAudioChunk) and e.audio == b"\x01\x00\x02\x00" for e in events)
    assert any(isinstance(e, GeminiLiveToolCall) and e.name == "book_appointment" for e in events)
    assert any(
        isinstance(e, GeminiLiveUsage) and e.prompt_tokens == 120 and e.response_tokens == 45 for e in events
    )
