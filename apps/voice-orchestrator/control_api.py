"""The worker's side of the Control Room: start a test call and try the speech and language vendors.

* ``POST /call/start`` makes a LiveKit room, joins it as the agent with the engines the request
  names, and returns a token for the person's browser.
* ``GET /lab/options`` lists the models and voices a call can use.
* ``POST /lab/speak`` reads one sentence in one voice and returns the audio.
* ``POST /lab/ask`` sends one typed question through the model and the verifier, with no audio.
* ``POST /lab/frame-employee`` sets up a Sandbox employee from the founder's free brief, or changes
  the current one as asked (pipeline/employee_brief.py).
* ``POST /lab/dictate`` makes a LiveKit room in which the founder's microphone is written down as
  they speak (dictation.py), and returns a token for their browser.

The routes exist only when BROWSER_CALL_ENABLED is true. They carry no login of their own: the
worker's port stays on the loopback interface and only the Control Room's server calls it. Every
request spends Sarvam or Gemini money, so only a few run at once.
"""

from __future__ import annotations

import asyncio
import io
import logging
import secrets
import time
import uuid
import wave
from collections.abc import Mapping
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any, Final

from aiohttp import web
from call_log import CallLog, ensure_voice_model
from call_services import CallServices
from call_session import (
    AGENT_IDENTITY,
    ASR_LANGUAGES,
    EMOTION_STYLES,
    PACE_MAX,
    PACE_MIN,
    TTS_SAMPLE_RATE,
    VOICES,
    CallSession,
    CallSettings,
    EngineOptions,
)
from dictation import SCRIBE_IDENTITY, DictationSession, DictationSettings
from engines import TTS_ENGINES, Engines, EngineUnavailableError
from livekit import api as livekit_api
from phone_calls import DialRefusedError, PhoneCalls
from pipeline import employee_brief
from pipeline.ambient_mixer import (
    AMBIENT_PRESETS,
    AMBIENT_VOLUME_DEFAULT,
    AMBIENT_VOLUME_MAX,
    AMBIENT_VOLUME_MIN,
    AmbientAudioMixer,
    clamp_ambient_volume,
    normalize_ambient_preset,
)
from pipeline.answer_templates import LANGUAGES
from pipeline.business_extractor import extract_business_brain_llm
from settings import Settings
from tenant_facts import (
    TenantFactsError,
    build_playground_facts,
    load_plan_voice_profile,
    load_tenant_facts,
)
from voice_loop import TenantFacts, TurnTrace, VoiceLoop

from arohha_contracts.provider_gate import ResolvedProviders
from arohha_contracts.providers import (
    GEMINI_LIVE_DEFAULT_MODEL,
    SARVAM_REALTIME_ASR_MODELS,
    LlmStreamingProvider,
    ProviderError,
    ProviderTimeoutError,
    StreamingTtsProvider,
    TtsAudioChunk,
    TtsSessionClosed,
    TtsSessionConfig,
    TtsUtteranceDone,
)

logger = logging.getLogger("control-api")

_TOKEN_MARGIN: Final = timedelta(minutes=5)
_LAB_TEXT_LIMIT: Final = 400
_LAB_TIMEOUT_S: Final = 20.0
_LAB_CONCURRENCY: Final = 2
# Microphones being written down at once in the Voice Lab.
_DICTATION_LIMIT: Final = 2
_DICTATION_LANGUAGES: Final = frozenset({"auto", "te-IN", "hi-IN", "en-IN"})
# The request fields that choose a call's engines (see ControlApi._engine).
_ENGINE_KEYS: Final = frozenset(
    {
        "tts_engine",
        "voices",
        "unified_voice",
        "asr_language",
        "redetect_language",
        "ambient_sound",
        "ambient_volume",
        "call_mode",
        "gemini_live_model",
        "gemini_live_voice",
        "llm_model",
        "asr_model",
        "silence_ms",
        "barge_in",
        "pace",
        "emotion",
    }
)


class _BadRequest(Exception):
    pass


def _ms(later: float | None, earlier: float) -> int | None:
    return None if later is None else round((later - earlier) * 1000)


async def _body(request: web.Request) -> Mapping[str, Any]:
    if not request.can_read_body:
        return {}
    try:
        body = await request.json()
    except ValueError:
        raise _BadRequest("the request body is not JSON") from None
    if not isinstance(body, Mapping):
        raise _BadRequest("the request body must be a JSON object")
    return body


def _text(body: Mapping[str, Any], name: str) -> str:
    value = body.get(name)
    if not isinstance(value, str) or not value.strip():
        raise _BadRequest(f"{name} is required")
    if len(value) > _LAB_TEXT_LIMIT:
        raise _BadRequest(f"{name} is longer than {_LAB_TEXT_LIMIT} characters")
    return value.strip()


def _language(body: Mapping[str, Any]) -> str:
    language = body.get("language")
    if language not in LANGUAGES:
        raise _BadRequest(f"language must be one of {', '.join(LANGUAGES)}")
    return str(language)


def _error(message: str, status: int) -> web.Response:
    return web.json_response({"error": message}, status=status)


class ControlApi:
    """Starts test calls, keeps count of the ones in progress, and serves the lab requests."""

    def __init__(
        self,
        settings: Settings,
        providers: ResolvedProviders,
        phone: PhoneCalls | None = None,
        services: CallServices | None = None,
    ) -> None:
        self._settings = settings
        self._providers = providers
        self._phone = phone
        self._services = services or CallServices()
        self._engines = Engines(providers)
        self._calls: set[asyncio.Task[None]] = set()
        self._notes: set[asyncio.Task[None]] = set()
        self._lab = asyncio.Semaphore(_LAB_CONCURRENCY)
        self._voice_model_ready = False

    # -- shared ---------------------------------------------------------------

    def _engine(self, body: Mapping[str, Any], facts: TenantFacts | None = None) -> EngineOptions:
        """The engines a request asks for. Anything it leaves out takes the phone call's default."""
        tts_engine = str(body.get("tts_engine") or (facts.agent_tts_engine if facts else None) or "sarvam")
        if tts_engine == "sarvam":
            voices = dict(VOICES)
        elif tts_engine == "sarvam_v3":
            voices = dict.fromkeys(VOICES, "priya")
        else:
            voices = {}
        asked = body.get("voices")
        if asked is not None and not isinstance(asked, Mapping):
            raise _BadRequest("voices must be an object of language to voice name")
        if asked is None and tts_engine in {"sarvam", "sarvam_v3"} and facts is not None:
            if facts.agent_voices:
                voices.update(facts.agent_voices)
        elif isinstance(asked, Mapping):
            voices.update({str(language): str(voice) for language, voice in asked.items()})
        default_unified = facts.agent_unified_voice if facts is not None else False
        unified_voice = bool(body.get("unified_voice", default_unified))
        if unified_voice and voices:
            anchor = (
                facts.primary_language
                if facts is not None and facts.primary_language in VOICES
                else "te-IN"
            )
            chosen = voices.get(anchor) or next(iter(voices.values()))
            if chosen:
                voices = dict.fromkeys(VOICES, chosen)
        asr_language = str(body.get("asr_language", "auto"))
        redetect_language = body.get("redetect_language", True) is not False
        if (
            facts is not None
            and (facts.language_mode == "STRICT" or len(facts.supported_languages) == 1)
            and "asr_language" not in body
            and facts.primary_language in LANGUAGES
        ):
            asr_language = facts.primary_language
            redetect_language = False
        ambient_raw = body.get(
            "ambient_sound", facts.agent_ambient_sound if facts is not None else "NONE"
        )
        ambient_sound = normalize_ambient_preset(str(ambient_raw or "NONE"))
        default_amb_vol = (
            facts.agent_ambient_volume
            if facts is not None and facts.agent_ambient_volume is not None
            else AMBIENT_VOLUME_DEFAULT
        )
        ambient_volume = clamp_ambient_volume(body.get("ambient_volume", default_amb_vol))
        call_mode = str(
            body.get("call_mode") or (facts.agent_call_mode if facts else None) or "PIPELINE"
        ).strip().upper()
        gemini_live_model = str(body.get("gemini_live_model") or GEMINI_LIVE_DEFAULT_MODEL).strip()
        gemini_live_voice = str(
            body.get("gemini_live_voice") or (facts.agent_gemini_live_voice if facts else None) or "Aoede"
        ).strip()
        try:
            return EngineOptions(
                tts_engine=tts_engine,
                llm_model=str(body.get("llm_model", self._settings.gemini_primary_model)),
                asr_model=str(body.get("asr_model", EngineOptions.asr_model)),
                asr_language=asr_language,
                redetect_language=redetect_language,
                silence_ms=int(body.get("silence_ms", 500)),
                barge_in=body.get("barge_in", True) is not False,
                pace=float(body.get("pace", 1.0)),
                emotion=str(body.get("emotion", "WARM_FRIENDLY")),
                voices=voices,
                ambient_sound=ambient_sound,
                ambient_volume=ambient_volume,
                unified_voice=unified_voice,
                call_mode=call_mode,
                gemini_live_model=gemini_live_model,
                gemini_live_voice=gemini_live_voice,
            )
        except (TypeError, ValueError) as error:
            raise _BadRequest(str(error)) from None

    async def _facts(self, body: Mapping[str, Any]) -> TenantFacts:
        sandbox_raw = body.get("sandbox")
        if body.get("mode") == "sandbox" or isinstance(sandbox_raw, Mapping):
            payload = sandbox_raw if isinstance(sandbox_raw, Mapping) else body
            return build_playground_facts(payload)
        settings = self._settings
        if settings.database_url is None or settings.billing_database_url is None:
            raise web.HTTPServiceUnavailable(text="The worker has no database settings.")
        slug = str(body.get("tenant", settings.browser_call_tenant_slug))
        raw_agent_id = body.get("agent_id")
        agent_uuid: uuid.UUID | None = None
        if isinstance(raw_agent_id, str) and raw_agent_id.strip():
            try:
                agent_uuid = uuid.UUID(raw_agent_id.strip())
            except ValueError:
                raise _BadRequest("agent_id must be a valid UUID") from None
        try:
            # Browser calls and chats are tests: the employee they name runs even while paused.
            return await load_tenant_facts(
                slug,
                settings.database_url.get_secret_value(),
                settings.billing_database_url.get_secret_value(),
                agent_id=agent_uuid,
                include_paused=True,
            )
        except TenantFactsError as error:
            raise _BadRequest(f"{error}. Load the fact list first.") from None
        except OSError:
            logger.exception("the database could not be reached")
            raise web.HTTPServiceUnavailable(text="The database could not be reached.") from None

    def _token(self, room: str, identity: str, name: str) -> str:
        settings = self._settings
        grants = livekit_api.VideoGrants(room_join=True, room=room, can_publish=True, can_subscribe=True)
        return (
            livekit_api.AccessToken(
                settings.livekit_api_key.get_secret_value(), settings.livekit_api_secret.get_secret_value()
            )
            .with_identity(identity)
            .with_name(name)
            .with_grants(grants)
            .with_ttl(timedelta(seconds=settings.max_call_seconds) + _TOKEN_MARGIN)
            .to_jwt()
        )

    # -- a test call ----------------------------------------------------------

    async def _run(self, session: CallSession, room: str) -> None:
        try:
            await session.run()
        except Exception:
            logger.exception("call in room %s failed", room)

    async def _call_log(self, facts: TenantFacts) -> CallLog | None:
        settings = self._settings
        if facts.tenant_id is None or facts.fact_graph_id is None:
            return None
        assert settings.database_url is not None
        assert settings.billing_database_url is not None
        if not self._voice_model_ready:
            await ensure_voice_model(settings.billing_database_url.get_secret_value())
            self._voice_model_ready = True
        recordings = Path(settings.recordings_dir) if settings.recordings_dir else None
        return CallLog(
            settings.database_url.get_secret_value(),
            facts.tenant_id,
            facts.fact_graph_id,
            recordings,
            agent_id=facts.agent_id,
        )

    async def start_call(self, request: web.Request) -> web.Response:
        settings = self._settings
        if len(self._calls) >= settings.max_concurrent_calls:
            return _error("Another test call is in progress. Try again shortly.", 429)
        try:
            body = await _body(request)
            facts = await self._facts(body)
            if (
                body.get("use_plan_profile")
                and settings.billing_database_url is not None
                and facts.tenant_id is not None
            ):
                engine = await load_plan_voice_profile(
                    facts.slug,
                    settings.billing_database_url.get_secret_value(),
                    default_llm_model=settings.gemini_primary_model,
                    default_asr_model=settings.default_asr_model,
                    voice_overrides=facts.agent_voices,
                    primary_language=facts.primary_language,
                    supported_languages=facts.supported_languages,
                    language_mode=facts.language_mode,
                    agent_pace=facts.agent_pace,
                    agent_emotion=facts.agent_emotion,
                    agent_barge_in=facts.agent_barge_in,
                    agent_silence_ms=facts.agent_silence_ms,
                    agent_tts_engine=facts.agent_tts_engine,
                    agent_unified_voice=facts.agent_unified_voice,
                    agent_ambient_sound=facts.agent_ambient_sound,
                    agent_ambient_volume=facts.agent_ambient_volume,
                    agent_call_mode=facts.agent_call_mode,
                    agent_gemini_live_voice=facts.agent_gemini_live_voice,
                )
            else:
                engine = self._engine(body, facts)
            llm = self._engines.llm(engine.llm_model)
            tts = self._engines.tts(engine.tts_engine)
            log = await self._call_log(facts)
            meter = self._services.meter(log) if body.get("meter_billing") is True else None
        except (_BadRequest, EngineUnavailableError) as error:
            return _error(str(error), 400)
        except web.HTTPServiceUnavailable as error:
            return _error(error.text or "Not available.", 503)
        except OSError:
            logger.exception("the database could not be reached")
            return _error("The database could not be reached.", 503)

        room = f"web-{secrets.token_hex(6)}"
        session = CallSession(
            CallSettings(
                livekit_url=settings.livekit_url,
                token=self._token(room, AGENT_IDENTITY, facts.persona),
                room_name=room,
                engine=engine,
                max_seconds=settings.max_call_seconds,
            ),
            facts,
            llm,
            self._providers.streaming_asr,
            tts,
            log,
            meter,
            self._services.consent,
            self._services.cogs,
            self._services.memory,
            self._services.post_call,
            fallback_tts=self._providers.streaming_tts,
        )
        task = asyncio.create_task(self._run(session, room))
        self._calls.add(task)
        task.add_done_callback(self._calls.discard)
        return web.json_response(
            {
                "livekit_url": settings.browser_livekit_url,
                "token": self._token(room, f"caller-{secrets.token_hex(4)}", "Caller"),
                "room": room,
                "call_id": None if log is None else str(log.call_id),
                "tenant": facts.slug,
                "engine": engine.as_json(),
            }
        )

    async def call_owner(self, request: web.Request) -> web.Response:
        """Ring a test mobile (sandbox) or the business owner's mobile (tenant simulator)."""
        if self._phone is None:
            return _error("The phone line is not set up on this server.", 400)
        try:
            body = await _body(request)
            is_sandbox = body.get("mode") == "sandbox" or isinstance(body.get("sandbox"), Mapping)
            if is_sandbox:
                facts = await self._facts(body)
                if facts.agent_role == "INBOUND_RECEPTIONIST":
                    # The agent places this call, so it speaks as the caller, not as a receptionist.
                    facts = replace(facts, agent_role="OUTBOUND_SALES")
                engine = self._engine(body, facts)
                llm = self._engines.llm(engine.llm_model)
                tts = self._engines.tts(engine.tts_engine)
                phone_e164 = str(body.get("phone_e164") or "").strip()
                placed = await self._phone.call_sandbox_phone(phone_e164, facts, engine, llm, tts)
                return web.json_response({"status": "answered", **placed})

            raw_agent = body.get("agent_id")
            agent_uuid: uuid.UUID | None = None
            if isinstance(raw_agent, str) and raw_agent.strip():
                try:
                    agent_uuid = uuid.UUID(raw_agent.strip())
                except ValueError:
                    raise _BadRequest("agent_id must be a valid UUID") from None
            # A business ringing its own phone hears what its callers will hear: the plan's voice
            # settings and the agent's own voice, resolved by the phone line like every real call.
            # Only explicit choices (the Control Room's simulator sends them) replace those.
            chosen_engine: EngineOptions | None = None
            chosen_llm: LlmStreamingProvider | None = None
            chosen_tts: StreamingTtsProvider | None = None
            if _ENGINE_KEYS.intersection(body):
                chosen_engine = self._engine(body)
                chosen_llm = self._engines.llm(chosen_engine.llm_model)
                chosen_tts = self._engines.tts(chosen_engine.tts_engine)
            raw_tenant = body.get("tenant")
            tenant_slug = (
                str(raw_tenant).strip() if isinstance(raw_tenant, str) and raw_tenant.strip() else None
            )
            meter_billing = body.get("meter_billing") is True
            raw_ring = body.get("ring_timeout_seconds")
            ring_timeout: int | None = (
                int(raw_ring)
                if isinstance(raw_ring, int) and not isinstance(raw_ring, bool) and raw_ring > 0
                else None
            )
            placed = await self._phone.call_owner(
                chosen_engine,
                chosen_llm,
                chosen_tts,
                tenant_slug=tenant_slug,
                agent_id=agent_uuid,
                meter_billing=meter_billing,
                ring_timeout_seconds=ring_timeout,
            )
        except (_BadRequest, DialRefusedError, EngineUnavailableError) as error:
            return _error(str(error), 400)
        return web.json_response({"status": "answered", **placed})

    # -- the lab --------------------------------------------------------------

    async def options(self, _: web.Request) -> web.Response:
        catalogue = await self._engines.catalogue()
        return web.json_response(
            {
                "defaults": EngineOptions(llm_model=self._settings.gemini_primary_model).as_json(),
                "llm": catalogue["llm"],
                "tts_engines": catalogue["tts_engines"],
                "asr_models": sorted(SARVAM_REALTIME_ASR_MODELS),
                "asr_languages": list(ASR_LANGUAGES),
                "languages": list(LANGUAGES),
                "emotions": [
                    {"id": key, "label": label, "description": desc}
                    for key, (label, desc) in EMOTION_STYLES.items()
                ],
                "pace_range": {"min": PACE_MIN, "max": PACE_MAX, "step": 0.05, "default": 1.0},
                "ambient_presets": [
                    {"id": key, "label": label, "description": desc}
                    for key, (label, desc) in AMBIENT_PRESETS.items()
                ],
                "ambient_volume_range": {
                    "min": AMBIENT_VOLUME_MIN,
                    "max": AMBIENT_VOLUME_MAX,
                    "step": 0.01,
                    "default": AMBIENT_VOLUME_DEFAULT,
                },
                "call_modes": ["PIPELINE", "GEMINI_LIVE"],
                "gemini_live": catalogue.get("gemini_live"),
                "can_call_owner": self._phone is not None and self._phone.can_dial,
                "calls_in_progress": len(self._calls),
                "max_concurrent_calls": self._settings.max_concurrent_calls,
            }
        )

    async def speak(self, request: web.Request) -> web.Response:
        try:
            body = await _body(request)
            text = _text(body, "text")
            language = _language(body)
            speaker = _text(body, "speaker")
            engine = str(body.get("engine", "sarvam"))
            raw_pace = body.get("pace", 1.0)
            try:
                pace = round(float(raw_pace), 2)
            except (TypeError, ValueError):
                raise _BadRequest("pace must be a number") from None
            if not PACE_MIN <= pace <= PACE_MAX:
                raise _BadRequest(f"pace must be between {PACE_MIN} and {PACE_MAX}")
            ambient_sound = normalize_ambient_preset(str(body.get("ambient_sound") or "NONE"))
            ambient_volume = clamp_ambient_volume(body.get("ambient_volume", AMBIENT_VOLUME_DEFAULT))
            provider = self._engines.tts(engine)
        except (_BadRequest, EngineUnavailableError) as error:
            return _error(str(error), 400)
        vendor = TTS_ENGINES[engine].label
        started = time.perf_counter()
        first_audio: float | None = None
        audio = bytearray()
        try:
            async with self._lab, asyncio.timeout(_LAB_TIMEOUT_S):
                session = await provider.open_session(
                    TtsSessionConfig(
                        model=TTS_ENGINES[engine].model,
                        language_code=language,
                        speaker=speaker,
                        sample_rate_hz=TTS_SAMPLE_RATE,
                        codec="linear16",
                        pace=pace,
                    )
                )
                try:
                    connected = time.perf_counter()
                    await session.send_text(text)
                    await session.flush()
                    async for event in session.events():
                        if isinstance(event, TtsAudioChunk):
                            if first_audio is None:
                                first_audio = time.perf_counter()
                            audio.extend(event.audio)
                        elif isinstance(event, TtsUtteranceDone):
                            break
                        elif isinstance(event, TtsSessionClosed):
                            return _error(f"{vendor} closed the session: {event.reason}", 502)
                finally:
                    await session.aclose()
        except TimeoutError:
            return _error(f"{vendor} sent no audio in time.", 504)
        except ProviderError as error:
            return _error(f"{type(error).__name__}: {error}", 502)
        if not audio:
            return _error(f"{vendor} returned no audio for this voice.", 502)
        pcm_out = bytes(audio[: len(audio) - len(audio) % 2])
        mixer = AmbientAudioMixer(ambient_sound, ambient_volume, TTS_SAMPLE_RATE)
        if mixer.enabled:
            pcm_out = mixer.mix_buffer(pcm_out)
        file = io.BytesIO()
        with wave.open(file, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(TTS_SAMPLE_RATE)
            wav.writeframes(pcm_out)
        return web.Response(
            body=file.getvalue(),
            content_type="audio/wav",
            headers={
                "X-Connect-Ms": str(_ms(connected, started)),
                "X-First-Audio-Ms": str(_ms(first_audio, connected)),
                "X-Total-Ms": str(_ms(time.perf_counter(), connected)),
                "X-Audio-Seconds": f"{len(audio) / (TTS_SAMPLE_RATE * 2):.2f}",
                "X-Characters": str(len(text)),
            },
        )

    async def ask(self, request: web.Request) -> web.Response:
        try:
            body = await _body(request)
            text = _text(body, "text")
            facts = await self._facts(body)
            if (body.get("enforce_agent_language") and facts.language_mode == "STRICT") or body.get(
                "language"
            ) is None:
                language = facts.primary_language if facts.primary_language in LANGUAGES else "en-IN"
            else:
                language = _language(body)
            model = str(body.get("llm_model", self._settings.gemini_primary_model))
            raw_guardrail = body.get("guardrail_mode")
            if isinstance(raw_guardrail, str) and raw_guardrail.strip().upper() in {
                "CONVERSATIONAL_GROUNDED",
                "STRICT_TEMPLATE",
            }:
                facts = replace(facts, guardrail_mode=raw_guardrail.strip().upper())
            raw_history = body.get("history")
            history: list[dict[str, str]] = []
            if isinstance(raw_history, list):
                for entry in raw_history[-24:]:
                    if not isinstance(entry, Mapping):
                        continue
                    role = str(entry.get("role") or "").strip().lower()
                    htext = str(entry.get("text") or "").strip()
                    if role in {"user", "model"} and htext:
                        history.append({"role": role, "text": htext[:800]})
            llm = self._engines.llm(model)
        except (_BadRequest, EngineUnavailableError) as error:
            return _error(str(error), 400)
        except web.HTTPServiceUnavailable as error:
            return _error(error.text or "Not available.", 503)
        trace = TurnTrace()
        parts: list[dict[str, Any]] = []
        started = time.perf_counter()
        try:
            async with self._lab, asyncio.timeout(_LAB_TIMEOUT_S):
                loop = VoiceLoop(facts, llm, model)
                if history:
                    loop.load_history(history)
                async for part in loop.answer(text, language, trace):
                    parts.extend(
                        {"kind": part.template or part.kind, "text": clause} for clause in part.clauses
                    )
        except TimeoutError:
            return _error("The model did not finish in time.", 504)
        usage = trace.usage
        return web.json_response(
            {
                "model": model,
                "guardrail_mode": facts.guardrail_mode,
                "spoken": parts,
                "model_output": trace.model_output.strip(),
                "escalated": trace.escalated,
                "reasons": trace.reasons,
                "llm_error": trace.llm_error,
                "ms": {
                    "first_text": _ms(trace.llm_first_text_at, started),
                    "first_checked": _ms(trace.first_checked_at, started),
                    "total": _ms(time.perf_counter(), started),
                },
                "tokens": None
                if usage is None
                else {
                    "prompt": usage.prompt_token_count,
                    "cached": usage.cached_content_token_count,
                    "output": usage.candidates_token_count,
                },
            }
        )

    async def extract_business(self, request: web.Request) -> web.Response:
        try:
            body = await _body(request)
            raw_text = str(body.get("raw_text") or "").strip()
            if not raw_text:
                raise _BadRequest("raw_text is required")
            if len(raw_text) > 12000:
                raw_text = raw_text[:12000]
            brand_name = str(body.get("brand_name") or "").strip()[:120]
            primary_language = str(body.get("primary_language") or "te-IN").strip()
            if primary_language not in LANGUAGES:
                primary_language = "te-IN"
            model = str(body.get("llm_model") or self._settings.gemini_primary_model)
            llm = self._engines.llm(model)
        except (_BadRequest, EngineUnavailableError) as error:
            return _error(str(error), 400)
        try:
            async with self._lab:
                draft = await extract_business_brain_llm(
                    raw_text,
                    llm=llm,
                    model=model,
                    brand_name=brand_name,
                    primary_language=primary_language,
                )
        except TimeoutError:
            return _error("Business extraction timed out.", 504)
        except (ValueError, ProviderError) as error:
            return _error(f"Could not extract business knowledge: {error}", 502)
        return web.json_response({"extracted": draft, "method": "gemini", "model": model})

    async def frame_employee(self, request: web.Request) -> web.Response:
        """A Sandbox employee from the founder's brief, or the current one with a change made."""
        try:
            body = await _body(request)
            brief = str(body.get("brief") or "")
            change = str(body.get("change") or "")
            raw_current = body.get("current")
            current = raw_current if isinstance(raw_current, Mapping) else None
            last_test = str(body.get("last_test") or "")
            if change.strip() and current is None:
                raise _BadRequest("There is no employee to change yet. Build one from a brief first.")
            if not change.strip() and not brief.strip():
                raise _BadRequest("Write or say a brief first.")
            # Gemini writes the employee whatever model the test calls use: it is the one that
            # keeps to the JSON shape.
            model = self._settings.gemini_primary_model
            llm = self._engines.llm(model)
        except (_BadRequest, EngineUnavailableError) as error:
            return _error(str(error), 400)
        started = time.perf_counter()
        try:
            async with self._lab:
                employee = await employee_brief.frame_employee(
                    llm=llm,
                    model=model,
                    brief=brief,
                    current=current if change.strip() else None,
                    change=change,
                    last_test=last_test,
                )
        except (TimeoutError, ProviderTimeoutError) as error:
            logger.warning("framing an employee took too long: %s", type(error).__name__)
            return _error("The model took too long to set the employee up. Try again.", 504)
        except ProviderError as error:
            logger.warning("framing an employee failed: %s: %s", type(error).__name__, error)
            return _error("The model could not be reached. Try again in a minute.", 502)
        except ValueError as error:
            return _error(f"The model's answer could not be used ({error}). Try again.", 502)
        return web.json_response(
            {"employee": employee, "model": model, "ms": _ms(time.perf_counter(), started)}
        )

    async def dictate(self, request: web.Request) -> web.Response:
        """A room in which the founder's microphone is written down as they speak."""
        if len(self._notes) >= _DICTATION_LIMIT:
            return _error("The microphone is already being written down in another tab.", 429)
        try:
            body = await _body(request)
        except _BadRequest as error:
            return _error(str(error), 400)
        language = str(body.get("language") or "auto")
        if language not in _DICTATION_LANGUAGES:
            return _error("language must be auto, te-IN, hi-IN or en-IN", 400)
        settings = self._settings
        room = f"note-{secrets.token_hex(6)}"
        session = DictationSession(
            DictationSettings(
                livekit_url=settings.livekit_url,
                token=self._token(room, SCRIBE_IDENTITY, "Arohha notes"),
                room_name=room,
                asr_model=settings.default_asr_model,
                language=language,
            ),
            self._providers.streaming_asr,
        )
        task = asyncio.create_task(session.run())
        self._notes.add(task)
        task.add_done_callback(self._notes.discard)
        return web.json_response(
            {
                "livekit_url": settings.browser_livekit_url,
                "token": self._token(room, f"founder-{secrets.token_hex(4)}", "Founder"),
                "room": room,
            }
        )

    async def aclose(self) -> None:
        tasks = [*self._calls, *self._notes]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self._engines.aclose()


def add_control_routes(app: web.Application, api: ControlApi) -> None:
    app.router.add_post("/call/start", api.start_call)
    app.router.add_post("/call/owner", api.call_owner)
    app.router.add_get("/lab/options", api.options)
    app.router.add_post("/lab/speak", api.speak)
    app.router.add_post("/lab/ask", api.ask)
    app.router.add_post("/lab/extract-business", api.extract_business)
    app.router.add_post("/lab/frame-employee", api.frame_employee)
    app.router.add_post("/lab/dictate", api.dictate)
