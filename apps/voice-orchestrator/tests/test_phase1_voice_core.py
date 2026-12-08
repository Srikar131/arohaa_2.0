"""Phase 1 end-to-end verification tests for the voice core, COGS, trunk routing, and lead dialer."""

from __future__ import annotations

import array
import datetime as dt
import math
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from billing.journal import SettlementRejectedError, _validate
from call_cogs import DEFAULT_RATE_CARD, CallUsageMetrics, calculate_call_cogs
from lead_calls import LeadDialer
from phone_calls import PhoneCalls
from pipeline.answer_templates import speak_turn
from pipeline.asr_normalizer import AsrNormalizer, build_asr_biasing, clarification_prompt
from pipeline.audio_frontend import SAMPLE_RATE_HZ, AudioFrontend
from pipeline.fact_list import read_fact_list
from pipeline.prosody_normalizer import ProsodyNormalizer, micro_filler
from pipeline.turn_detector import EXTENDED_SILENCE_MS, MIN_SILENCE_MS, IndicTurnDetector, VoicemailDetector
from pipeline.zero_guess_verifier import SessionFacts, VerifyContext
from settings import Settings
from tenant_facts import tenant_facts
from trunk_manager import TrunkManager, TrunkSpec

from arohha_contracts.generated.billing_v1 import CallSettlement

FACTS_PATH = Path(__file__).resolve().parents[3] / "tenants" / "arohha" / "facts.toml"


def _tenant_facts() -> Any:
    compiled = read_fact_list(FACTS_PATH)
    return tenant_facts(
        compiled.tenant.slug,
        uuid.uuid4(),
        compiled.maps_document(str(uuid.uuid4()), 1),
        compiled.canonical_json,
        compiled.prompt_prefix,
        industry_vertical=compiled.tenant.industry_vertical,
        phoneme_lexicon=(
            ("Arohha", "te-IN", "ఆరోహా"),
            ("Hitech city", "en-IN", "Hi-Tech City"),
        ),
    )


def _pcm_frame(amplitude: int, freq_hz: float = 320.0, noise: int = 0) -> bytes:
    n = SAMPLE_RATE_HZ * 20 // 1000
    buf = array.array("h", [0] * n)
    for i in range(n):
        sig = amplitude * math.sin(2.0 * math.pi * freq_hz * i / SAMPLE_RATE_HZ)
        dc_rumble = noise * math.sin(2.0 * math.pi * 40.0 * i / SAMPLE_RATE_HZ)
        buf[i] = int(max(-32767, min(32767, sig + dc_rumble)))
    return buf.tobytes()


def test_audio_frontend_cleans_rumble_and_detects_speech() -> None:
    frontend = AudioFrontend()
    # Quiet low-frequency ceiling-fan rumble should not trigger speech
    rumble = _pcm_frame(amplitude=0, noise=450)
    quiet_stats = frontend.process(rumble)
    assert not quiet_stats.is_speech

    # Quiet caller speech (1500 amplitude) should be detected and gently boosted toward target RMS
    speech = _pcm_frame(amplitude=1500, freq_hz=420.0, noise=300)
    speech_stats = frontend.process(speech)
    assert speech_stats.is_speech
    assert len(speech_stats.pcm) == len(speech)
    assert speech_stats.rms > 800.0


def test_asr_biasing_and_accent_repair_preserve_numbers_and_repair_terms() -> None:
    facts = _tenant_facts()
    biasing = build_asr_biasing(facts)
    assert "Arohha" in biasing.keyterms
    assert len(biasing.keyterms) <= 40
    assert len(biasing.prompt) <= 240

    normalizer = AsrNormalizer.from_facts(facts)
    repaired = normalizer.normalize("What is the prise and diskaunt on watsap?", "en-IN")
    assert "price" in repaired.text
    assert "discount" in repaired.text
    assert "WhatsApp" in repaired.text
    assert not repaired.is_unclear
    assert len(repaired.repairs) == 3

    unclear = normalizer.normalize("...", "te-IN")
    assert unclear.is_unclear
    assert "clear" in clarification_prompt("te-IN").lower()


def test_turn_detector_and_voicemail_amd() -> None:
    eot = IndicTurnDetector()
    # Incomplete Telugu/Hindi thoughts wait longer
    assert eot.recommended_silence_ms("నాకు రేపు సాయంత్రం కానీ") == EXTENDED_SILENCE_MS
    assert eot.recommended_silence_ms("मुझे एक appointment लेकिन") == EXTENDED_SILENCE_MS
    # Clear questions commit quickly
    assert eot.recommended_silence_ms("ఒక నిమిషానికి ఎంత అవుతుంది?") == MIN_SILENCE_MS
    assert eot.recommended_silence_ms("What is the consultation price please") == MIN_SILENCE_MS

    amd = VoicemailDetector()
    assert amd.check("Hello?", elapsed_seconds=1.2) is None
    hit = amd.check("The number you have dialled is currently switched off", elapsed_seconds=2.5)
    assert hit is not None
    assert "AMD_" in hit


def test_prosody_normalizer_and_refreshed_templates_pass_verifier() -> None:
    facts = _tenant_facts()
    prosody = ProsodyNormalizer(facts.phoneme_lexicon)
    prepared = prosody.prepare("Arohha price ₹600 and 18% GST", "te-IN")
    assert "ఆరోహా" in prepared
    assert "600 రూపాయలు" in prepared
    assert "18 శాతం" in prepared
    assert micro_filler("hi-IN")

    # Verify refreshed templates in all 3 languages pass zero_guess_verifier
    session = SessionFacts()
    for lang in ("te-IN", "hi-IN", "en-IN"):
        ctx = VerifyContext(
            caller_last_turn="price and address please",
            now_ist=dt.datetime(2026, 11, 25, 11, 0, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30))),
            language=lang,
        )
        turn = speak_turn(
            [
                {"template": "PRICE", "item_id": "CALL_PER_MINUTE"},
                {"template": "ADDRESS"},
                {"template": "ESCALATION"},
            ],
            facts.data,
            session,
            ctx,
        )
        assert len(turn.spoken) == 3
        assert turn.spoken[0].template == "PRICE"
        assert turn.spoken[1].template == "ADDRESS"
        assert turn.spoken[2].escalated


def test_dynamic_plan_validation_and_paisa_to_paisa_cogs() -> None:
    # Dynamic prepaid rate (e.g. Starter plan = 275 paise/pulse = Rs 5.50/min) is accepted
    valid_starter = CallSettlement(
        event_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        call_id=uuid.uuid4(),
        billing_mode="PREPAID_WALLET",
        pulse_cost_paise=275,
        reserved_pulses=2,
        billed_pulses=2,
        charged_paise=550,
        refund_paise=0,
        answered_seconds=45,
        ended_at=dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.UTC),
        settled_by="WORKER",
    )
    _validate(valid_starter)

    # Tampered charge mismatch is still rejected
    bad_charge = valid_starter.model_copy(update={"charged_paise": 500})
    with pytest.raises(SettlementRejectedError):
        _validate(bad_charge)

    # Exact 6-layer COGS calculation
    metrics = CallUsageMetrics(
        call_id=valid_starter.call_id,
        tenant_id=valid_starter.tenant_id,
        call_duration_seconds=65,
        billed_pulses=3,
        retail_revenue_paise=825,
        telco_route_key="PLIVO_OUTBOUND",
        asr_model="saaras:v3-realtime",
        asr_audio_seconds=65.0,
        asr_speech_seconds=28.0,
        llm_model_id="gemini-3.5-flash",
        llm_input_tokens_uncached=4000,
        llm_input_tokens_cached=12000,
        llm_output_tokens=300,
        tts_provider="sarvam",
        tts_characters=240,
        infra_worker_seconds=66.0,
        whatsapp_templates_sent=1,
    )
    cogs = calculate_call_cogs(metrics, DEFAULT_RATE_CARD)
    assert cogs.telco_pulses == 2  # ceil(65 / 60)
    assert cogs.total_cogs_subpaise == (
        cogs.telco_cost_subpaise
        + cogs.asr_cost_subpaise
        + cogs.llm_cost_subpaise
        + cogs.tts_cost_subpaise
        + cogs.infra_cost_subpaise
        + cogs.whatsapp_cost_subpaise
    )
    assert Decimal("0.00") < cogs.gross_margin_percentage <= Decimal("100.00")


async def test_trunk_manager_lcr_failover_and_dialer_capacity() -> None:
    settings = Settings.model_validate(
        {
            "app_env": "development",
            "allow_mock_providers": True,
            "livekit_url": "ws://127.0.0.1:7880",
            "livekit_api_key": "key",
            "livekit_api_secret": "secret-secret-secret-secret-secret",
            "max_concurrent_calls": 50,
        }
    )
    assert settings.max_concurrent_calls == 50

    trunks = TrunkManager(settings)
    plivo = TrunkSpec(
        trunk_id="t-plivo",
        name="plivo",
        provider="PLIVO",
        direction="OUTBOUND",
        sip_address="plivo.example",
        livekit_trunk_id="lk-plivo",
        auth_username=None,
        auth_password=None,
        max_concurrent_channels=100,
        max_cps=10,
        cost_per_minute_subpaise=420_000,
        priority=100,
    )
    tata = TrunkSpec(
        trunk_id="t-tata",
        name="tata",
        provider="TATA_TELE",
        direction="OUTBOUND",
        sip_address="tata.example",
        livekit_trunk_id="lk-tata",
        auth_username=None,
        auth_password=None,
        max_concurrent_channels=300,
        max_cps=25,
        cost_per_minute_subpaise=250_000,
        priority=100,
    )
    trunks._trunks = [plivo, tata]

    ordered = trunks.candidates_for_outbound()
    assert [t.provider for t in ordered] == ["TATA_TELE", "PLIVO"]

    await trunks.acquire_outbound(tata)
    trunks.mark_failed(tata, cooldown_seconds=30.0)
    trunks.release_outbound(tata)
    failover = trunks.candidates_for_outbound()
    assert [t.provider for t in failover] == ["PLIVO"]

    phone = PhoneCalls(settings, providers=None)  # type: ignore[arg-type]
    dialer = LeadDialer("postgresql://u:p@127.0.0.1:5432/db", phone, max_concurrent_calls=50)
    assert dialer.available_slots() == 50
    await trunks.aclose()


def test_plan_voice_profile_pace_emotion_and_no_human_transfer() -> None:
    from agents.presets import VERTICAL_PRESETS
    from call_session import EngineOptions
    from tenant_facts import engine_options_from_profile, tenant_facts

    # Every vertical preset must exclude human transfer tools
    for team in VERTICAL_PRESETS.values():
        for member in team:
            assert "request_human_transfer" not in member.tools_enabled
            assert "transfer_to_human" not in member.tools_enabled

    # tenant_facts strips any legacy transfer tools and builds system_instruction cleanly
    compiled = read_fact_list(FACTS_PATH)
    loaded = tenant_facts(
        compiled.tenant.slug,
        uuid.uuid4(),
        compiled.maps_document(str(uuid.uuid4()), 1),
        compiled.canonical_json,
        compiled.prompt_prefix,
        tools_enabled=("capture_lead_details", "request_human_transfer", "transfer_to_human"),
    )
    assert loaded.tools_enabled == ("capture_lead_details",)

    # Plan voice profile honors configured TTS engines (falling back for unknown ones),
    # valid pace/emotion, and per-agent voice overrides
    opts = engine_options_from_profile(
        {
            "tts_engine": "cartesia",
            "pace": 1.15,
            "emotion": "ENERGETIC_SALES",
            "llm_model": "gemini-3.5-flash",
            "voices": {
                "te-IN": "kavitha_te_conversation",
                "hi-IN": "simran_hi_conversation",
                "en-IN": "simran_en_conversation",
            },
        },
        default_llm_model="gemini-3.5-flash",
        voice_overrides={
            "te-IN": "tarun_te_narration",
            "hi-IN": "aditya_hi_sales",
            "en-IN": "dev_en_conversational",
        },
    )
    assert opts.tts_engine == "cartesia"
    assert (
        engine_options_from_profile(
            {"tts_engine": "unknown_tts"}, default_llm_model="gemini-3.5-flash"
        ).tts_engine
        == "sarvam"
    )
    assert opts.pace == 1.15
    assert opts.emotion == "ENERGETIC_SALES"
    assert opts.voices["en-IN"] == "dev_en_conversational"
    assert opts.voices["hi-IN"] == "aditya_hi_sales"
    assert opts.voices["te-IN"] == "tarun_te_narration"
    assert opts.as_json()["pace"] == 1.15
    assert opts.as_json()["emotion"] == "ENERGETIC_SALES"

    male_facts = tenant_facts(
        compiled.tenant.slug,
        uuid.uuid4(),
        compiled.maps_document(str(uuid.uuid4()), 1),
        compiled.canonical_json,
        compiled.prompt_prefix,
        agent_gender="male",
        agent_voices={"hi-IN": "sunny_hi_ads"},
    )
    from dataclasses import replace

    male_hi = replace(male_facts, primary_language="hi-IN", persona="Sunny")
    line_hi, lang_hi = male_hi.greeting(outbound=True)
    assert lang_hi == "hi-IN"
    assert "बोल रहा हूँ" in line_hi

    with pytest.raises(ValueError, match="speaking pace"):
        EngineOptions(llm_model="gemini-3.5-flash", pace=2.5)


def test_gateway_fact_builder_compiles_for_voice_worker_templates() -> None:
    import sys

    gw_dir = str(Path(__file__).resolve().parents[3] / "apps" / "api-gateway")
    if gw_dir not in sys.path:
        sys.path.insert(0, gw_dir)
    from fact_builder import build_manual_fact_graph  # type: ignore[import-not-found]

    bundle = build_manual_fact_graph(
        {
            "brand_name": "Fresh Clinic",
            "legal_name": "Fresh Clinic LLP",
            "persona_name": "Kavya",
            "primary_language": "te-IN",
            "business_phone": "+919876543210",
            "address": {"line1": "Main Rd", "city": "Hyderabad", "state": "Telangana", "pincode": "500034"},
            "items": [{"name": "Consultation", "price_inr": 500, "duration_mins": 30}],
            "policies": [{"key": "parking_available", "value": True}, {"key": "home_visit", "value": False}],
            "about_lines": ["Fresh Clinic serves patients in Hyderabad."],
        }
    )
    doc = {
        "fact_graph_id": str(uuid.uuid4()),
        "version_number": 1,
        "bargaining_policy": bundle.bargaining_policy,
        "entity_price_map": bundle.entity_price_map,
        "policy_claim_map": bundle.policy_claim_map,
        "hours_map": bundle.hours_map,
        "fact_map": bundle.fact_map,
        "item_lexicon": bundle.item_lexicon,
    }
    loaded = tenant_facts(
        "fresh-clinic",
        uuid.uuid4(),
        doc,
        bundle.canonical_json,
        bundle.compiled_prompt_prefix,
    )
    ctx = VerifyContext(
        caller_last_turn="consultation price and parking available?",
        now_ist=dt.datetime(2026, 11, 27, 11, 0, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30))),
        language="te-IN",
    )
    turn = speak_turn(
        [
            {"template": "PRICE", "item_id": "CONSULTATION"},
            {"template": "POLICY", "policy_key": "parking_available"},
        ],
        loaded.data,
        SessionFacts(),
        ctx,
    )
    assert not turn.escalated
    assert len(turn.spoken) == 2


async def test_sarvam_asr_keyterms_json_encoding_and_model_gate() -> None:
    import json as py_json
    from urllib.parse import parse_qs, urlsplit

    from call_session import CallSession, CallSettings, EngineOptions
    from phone_calls import Lead
    from providers.sarvam import SarvamRealtimeAsr

    from arohha_contracts.providers import AsrSessionConfig, ProviderError

    captured_urls: list[str] = []

    class FakeWs:
        close_code = None

        async def send_str(self, data: str) -> None:
            return None

        async def close(self) -> None:
            return None

        def __aiter__(self) -> Any:
            return self

        async def __anext__(self) -> Any:
            raise StopAsyncIteration

    asr = SarvamRealtimeAsr("test-key")

    async def fake_connect(what: str, url: str, header: str) -> Any:
        captured_urls.append(url)
        return FakeWs()

    asr._connect = fake_connect  # type: ignore[method-assign]
    with pytest.raises(ProviderError, match="Sarvam closed the socket"):
        await asr.open_session(
            AsrSessionConfig(
                model="saaras:v4",
                language_code="auto",
                sample_rate_hz=16000,
                keyterms=("Arohha", "Banjara Hills"),
            )
        )
    assert len(captured_urls) == 1
    qs = parse_qs(urlsplit(captured_urls[0]).query)
    assert py_json.loads(qs["keyterms"][0]) == ["Arohha", "Banjara Hills"]

    # CallSession._open_asr must omit keyterms on saaras:v3-realtime and include them on saaras:v4
    seen_configs: list[Any] = []

    class RecordingAsrProvider:
        adapter_name = "recording_asr"

        async def open_session(self, config: AsrSessionConfig) -> Any:
            seen_configs.append(config)
            return FakeWs()

    compiled = read_fact_list(FACTS_PATH)
    facts = tenant_facts(
        compiled.tenant.slug,
        uuid.uuid4(),
        compiled.maps_document(str(uuid.uuid4()), 1),
        compiled.canonical_json,
        compiled.prompt_prefix,
    )
    sess_v3 = CallSession(
        CallSettings(
            livekit_url="ws://127.0.0.1:7880",
            token="t",
            room_name="r1",
            engine=EngineOptions(llm_model="gemini-3.5-flash", asr_model="saaras:v3-realtime"),
            max_seconds=60.0,
        ),
        facts,
        llm=None,  # type: ignore[arg-type]
        asr=RecordingAsrProvider(),  # type: ignore[arg-type]
        tts=None,  # type: ignore[arg-type]
    )
    await sess_v3._open_asr()
    assert len(seen_configs[-1].keyterms) == 0

    sess_v4 = CallSession(
        CallSettings(
            livekit_url="ws://127.0.0.1:7880",
            token="t",
            room_name="r2",
            engine=EngineOptions(llm_model="gemini-3.5-flash", asr_model="saaras:v4"),
            max_seconds=60.0,
        ),
        facts,
        llm=None,  # type: ignore[arg-type]
        asr=RecordingAsrProvider(),  # type: ignore[arg-type]
        tts=None,  # type: ignore[arg-type]
    )
    await sess_v4._open_asr()
    assert len(seen_configs[-1].keyterms) > 0

    aid = uuid.uuid4()
    lead = Lead(
        lead_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        phone_e164="+919876543210",
        name="Ravi",
        source="campaign",
        note=None,
        agent_id=aid,
    )
    assert lead.agent_id == aid

    from lead_calls import _CLAIM_LANE_SQL

    assert "ANYTIME_24X7" in _CLAIM_LANE_SQL


def test_playground_sandbox_facts_and_strict_asr_lock() -> None:
    from tenant_facts import build_playground_facts, engine_options_from_profile

    facts = build_playground_facts(
        {
            "brand_name": "Test Clinic",
            "persona_name": "Kavya",
            "primary_language": "te-IN",
            "language_mode": "STRICT",
            "items_text": "Consultation | 600 | 30 | visit, checkup",
            "policies_text": "parking_available | yes",
        }
    )
    assert facts.primary_language == "te-IN"
    assert facts.language_mode == "STRICT"
    assert "LANGUAGE LOCK" in facts.system_instruction
    assert "CONSULTATION" in facts.data.document["entity_price_map"]

    opts = engine_options_from_profile(
        {},
        default_llm_model="gemini-3.5-flash",
        primary_language="te-IN",
        supported_languages=("te-IN",),
        language_mode="STRICT",
    )
    assert opts.asr_language == "te-IN"
    assert opts.redetect_language is False


@pytest.mark.asyncio
async def test_call_meter_flushes_pending_wallet_credit_on_insufficient_funds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import call_billing
    from billing.wallet import ReserveOutcome
    from call_billing import Billing, CallMeter

    tid = uuid.uuid4()
    cid = uuid.uuid4()
    ev_id = uuid.uuid4()

    class _Tx:
        async def __aenter__(self) -> _Tx:
            return self

        async def __aexit__(self, *_: Any) -> None:
            return None

    class _FakeConn:
        async def fetch(self, sql: str, *_: Any) -> list[dict[str, Any]]:
            assert "WALLET_CREDIT" in sql
            return [{"event_id": ev_id}]

        async def execute(self, *_: Any) -> str:
            return "UPDATE 1"

    class _AcquireCtx:
        async def __aenter__(self) -> _FakeConn:
            return _FakeConn()

        async def __aexit__(self, *_: Any) -> None:
            return None

    class _FakePool:
        def acquire(self) -> _AcquireCtx:
            return _AcquireCtx()

        async def execute(self, *_: Any) -> str:
            return "UPDATE 1"

    billing = Billing("redis://127.0.0.1:7001", None, "postgresql://u:p@127.0.0.1:5432/db", "w1")
    billing._client = object()  # type: ignore[assignment]
    billing._scripts = object()  # type: ignore[assignment]
    billing._pool = _FakePool()  # type: ignore[assignment]
    meter = CallMeter(billing, tid, cid)
    meter._mode = "PREPAID_WALLET"
    meter._pulse_cost_paise = 300

    calls = 0

    async def _fake_reserve_pulse(*_: Any, **__: Any) -> ReserveOutcome:
        nonlocal calls
        calls += 1
        if calls == 1:
            return ReserveOutcome(code="INSUFFICIENT_FUNDS", balance_paise=0, reserved_pulses=0)
        return ReserveOutcome(code="PULSE_RESERVED_OK", balance_paise=49700, reserved_pulses=1)

    delivered: list[uuid.UUID] = []

    async def _fake_deliver(_scripts: Any, _conn: Any, _tenant: uuid.UUID, eid: uuid.UUID) -> str:
        delivered.append(eid)
        return "DELIVERED"

    monkeypatch.setattr(call_billing, "reserve_pulse", _fake_reserve_pulse)
    monkeypatch.setattr(call_billing, "deliver_wallet_credit", _fake_deliver)

    admitted = await meter._reserve(1)
    assert admitted is True
    assert delivered == [ev_id]
    assert meter.reserved_pulses == 1
