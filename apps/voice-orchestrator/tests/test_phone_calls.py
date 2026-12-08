"""The parts of the phone line that need no LiveKit: the caller's number and who may call the webhook."""

from __future__ import annotations

from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from phone_calls import PhoneCalls, add_phone_routes, caller_number
from settings import Settings


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [
        ({"sip.phoneNumber": "+919848012345"}, "+919848012345"),
        ({"sip.phoneNumber": "9848012345"}, "+919848012345"),
        ({"sip.phoneNumber": "09848012345"}, "+919848012345"),
        ({"sip.phoneNumber": "anonymous"}, None),
        ({"sip.phoneNumber": ""}, None),
        ({}, None),
    ],
)
def test_the_callers_number_is_kept_only_when_it_is_a_number(
    attributes: dict[str, str], expected: str | None
) -> None:
    assert caller_number(attributes) == expected


def test_a_phone_number_setting_must_be_in_international_form() -> None:
    base = {
        "app_env": "development",
        "allow_mock_providers": True,
        "livekit_url": "ws://127.0.0.1:7880",
        "livekit_api_key": "key",
        "livekit_api_secret": "secret-secret-secret-secret-secret",
    }
    assert (
        Settings.model_validate({**base, "phone_number_e164": "+918012345678"}).phone_number_e164
        == "+918012345678"
    )
    assert Settings.model_validate({**base, "phone_number_e164": " "}).phone_number_e164 is None
    with pytest.raises(ValueError, match="must look like"):
        Settings.model_validate({**base, "phone_number_e164": "08012345678"})


async def test_the_webhook_refuses_a_request_that_livekit_did_not_sign() -> None:
    settings = Settings.model_validate(
        {
            "app_env": "development",
            "allow_mock_providers": True,
            "livekit_url": "ws://127.0.0.1:7880",
            "livekit_api_key": "key",
            "livekit_api_secret": "secret-secret-secret-secret-secret",
            "phone_number_e164": "+918012345678",
        }
    )
    app = web.Application()
    add_phone_routes(app, PhoneCalls(settings, providers=None))  # type: ignore[arg-type]
    async with TestClient(TestServer(app)) as client:
        body = '{"event": "participant_joined", "room": {"name": "call-x"}}'
        unsigned = await client.post("/livekit/webhook", data=body)
        assert unsigned.status == 401
        forged = await client.post("/livekit/webhook", data=body, headers={"Authorization": "not-a-token"})
        assert forged.status == 401


def test_calls_are_placed_only_in_calling_hours_india_time() -> None:
    from datetime import UTC, datetime

    from phone_calls import within_calling_hours

    assert within_calling_hours(datetime(2026, 11, 14, 4, 0, tzinfo=UTC))  # 09:30 in India
    assert within_calling_hours(datetime(2026, 11, 14, 15, 0, tzinfo=UTC))  # 20:30 in India
    assert not within_calling_hours(datetime(2026, 11, 14, 15, 45, tzinfo=UTC))  # 21:15 in India
    assert not within_calling_hours(datetime(2026, 11, 14, 2, 0, tzinfo=UTC))  # 07:30 in India


async def test_dialing_is_refused_until_the_outbound_trunk_is_set_up() -> None:
    from call_session import EngineOptions
    from phone_calls import DialRefusedError

    settings = Settings.model_validate(
        {
            "app_env": "development",
            "allow_mock_providers": True,
            "livekit_url": "ws://127.0.0.1:7880",
            "livekit_api_key": "key",
            "livekit_api_secret": "secret-secret-secret-secret-secret",
            "phone_number_e164": "+918012345678",
        }
    )
    phone = PhoneCalls(settings, providers=None)  # type: ignore[arg-type]
    assert not phone.can_dial
    with pytest.raises(DialRefusedError, match="not set up"):
        await phone.call_owner(EngineOptions(llm_model="gemini-3.5-flash"), None, None)  # type: ignore[arg-type]


async def test_call_owner_allows_24x7_self_test_outside_calling_hours(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import uuid
    from unittest.mock import AsyncMock

    from call_session import EngineOptions
    from trunk_manager import TrunkSpec

    settings = Settings.model_validate(
        {
            "app_env": "development",
            "allow_mock_providers": True,
            "livekit_url": "ws://127.0.0.1:7880",
            "livekit_api_key": "key",
            "livekit_api_secret": "secret-secret-secret-secret-secret",
            "database_url": "postgresql://arohha_app:pw@db:5432/arohha",
            "billing_database_url": "postgresql://arohha_platform:pw@db:5432/arohha",
            "phone_number_e164": "+918012345678",
            "plivo_outbound_address": "sip.zt.plivo.com",
            "plivo_outbound_username": "outbound1",
            "plivo_outbound_password": "secret-password",
        }
    )
    phone = PhoneCalls(settings, providers=None)  # type: ignore[arg-type]
    tid = uuid.uuid4()
    monkeypatch.setattr(phone, "_owner_and_declaration", AsyncMock(return_value=(tid, "+919848012345", None)))
    monkeypatch.setattr(phone, "_check_outbound_balance", AsyncMock(return_value=None))
    trunk = TrunkSpec(
        trunk_id="t1",
        name="plivo",
        provider="PLIVO",
        direction="OUTBOUND",
        sip_address="sip.zt.plivo.com",
        livekit_trunk_id="tk1",
        auth_username=None,
        auth_password=None,
        max_concurrent_channels=50,
        max_cps=5,
        cost_per_minute_subpaise=420_000,
        priority=1,
    )
    monkeypatch.setattr(phone, "_ring", AsyncMock(return_value=("out-test24x7", trunk)))
    answer_mock = AsyncMock(return_value=None)
    monkeypatch.setattr(phone, "_answer", answer_mock)

    placed = await phone.call_owner(
        EngineOptions(llm_model="gemini-3.5-flash"),
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        tenant_slug="acme",
        meter_billing=True,
    )
    await asyncio.sleep(0)
    assert placed == {"room": "out-test24x7", "to_last4": "2345"}
    assert answer_mock.await_args is not None
    assert answer_mock.await_args.kwargs["outbound_declaration"] == "OWNER_SELF_TEST"


async def test_ensure_phone_line_updates_the_existing_trunk_in_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    import phone_calls
    from livekit import api as livekit_api

    updates: list[tuple[str, Any]] = []
    order: list[str] = []
    rules: list[Any] = []

    class _FakeSip:
        async def list_sip_inbound_trunk(self, _req: Any) -> Any:
            return SimpleNamespace(
                items=[
                    livekit_api.SIPInboundTrunkInfo(
                        sip_trunk_id="tk-old",
                        name="arohha-plivo-inbound",
                        metadata="kept",
                        krisp_enabled=True,
                        numbers=["+918012345678", "+914047362900"],
                        allowed_addresses=["1.1.1.1/32"],
                    )
                ]
            )

        async def create_sip_inbound_trunk(self, _req: Any) -> Any:
            raise AssertionError("LiveKit refuses a second inbound trunk for a number that has one")

        async def update_inbound_trunk(self, trunk_id: str, trunk: Any) -> Any:
            order.append("update_trunk")
            updates.append((trunk_id, trunk))
            return trunk

        async def list_sip_dispatch_rule(self, _req: Any) -> Any:
            return SimpleNamespace(items=list(rules))

        async def create_sip_dispatch_rule(self, req: Any) -> Any:
            order.append("create_rule")
            rule = SimpleNamespace(sip_dispatch_rule_id="dr-1", trunk_ids=list(req.trunk_ids))
            rules.append(rule)
            return rule

        async def delete_sip_trunk(self, _req: Any) -> Any:
            raise AssertionError("the only trunk for the number must not be deleted")

    fake_client = SimpleNamespace(sip=_FakeSip(), aclose=AsyncMock(return_value=None))
    monkeypatch.setattr(livekit_api, "LiveKitAPI", lambda *args, **kwargs: fake_client)

    settings = Settings.model_validate(
        {
            "app_env": "development",
            "allow_mock_providers": True,
            "livekit_url": "ws://127.0.0.1:7880",
            "livekit_api_key": "key",
            "livekit_api_secret": "secret-secret-secret-secret-secret",
            "phone_number_e164": "+918012345678",
            "sip_inbound_allowed_cidrs": "13.52.9.0/25,18.214.109.128/25",
        }
    )
    await phone_calls.ensure_phone_line(settings)
    assert order == ["update_trunk", "create_rule"]
    trunk_id, trunk = updates[0]
    assert trunk_id == "tk-old"
    assert list(trunk.numbers) == ["+918012345678", "+914047362900"]
    assert list(trunk.allowed_addresses) == ["13.52.9.0/25", "18.214.109.128/25"]
    # Settings the upgrade does not name are kept.
    assert (trunk.name, trunk.metadata, trunk.krisp_enabled) == ("arohha-plivo-inbound", "kept", True)
    assert rules[0].trunk_ids == ["tk-old"]


async def test_health_logs_requires_internal_token() -> None:
    from aiohttp.test_utils import TestClient as AioTestClient
    from aiohttp.test_utils import TestServer as AioTestServer
    from health_server import WorkerStatus, build_health_app

    app = build_health_app(WorkerStatus(max_age_seconds=30.0), logs_token="secret-worker-tok")
    async with AioTestClient(AioTestServer(app)) as client:
        unauth = await client.get("/logs")
        assert unauth.status == 401
        wrong = await client.get("/logs", headers={"X-Worker-Internal-Token": "wrong"})
        assert wrong.status == 401
        ok = await client.get("/logs", headers={"X-Worker-Internal-Token": "secret-worker-tok"})
        assert ok.status == 200
        body = await ok.json()
        assert "logs" in body


async def test_ringing_the_owner_uses_the_agents_own_voice_unless_the_request_picks_one() -> None:
    import uuid
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from call_session import EngineOptions
    from control_api import ControlApi, add_control_routes

    settings = Settings.model_validate(
        {
            "app_env": "development",
            "allow_mock_providers": True,
            "livekit_url": "ws://127.0.0.1:7880",
            "livekit_api_key": "key",
            "livekit_api_secret": "secret-secret-secret-secret-secret",
            "phone_number_e164": "+918012345678",
        }
    )
    phone = SimpleNamespace(
        can_dial=True, call_owner=AsyncMock(return_value={"room": "out-1", "to_last4": "2345"})
    )
    api = ControlApi(settings, providers=None, phone=phone)  # type: ignore[arg-type]
    api._engines = SimpleNamespace(  # type: ignore[assignment]
        llm=lambda model: f"llm:{model}", tts=lambda engine: f"tts:{engine}"
    )
    app = web.Application()
    add_control_routes(app, api)
    async with TestClient(TestServer(app)) as client:
        # The Business Portal's "Ring my phone" names only the business and the agent, so the
        # phone line resolves the plan's settings and the voice saved on the agent.
        portal = await client.post(
            "/call/owner",
            json={
                "tenant": "acme",
                "agent_id": str(uuid.uuid4()),
                "meter_billing": True,
                "ring_timeout_seconds": 18,
            },
        )
        assert portal.status == 200
        assert phone.call_owner.await_args.args == (None, None, None)

        # The Control Room's simulator picks the voice itself, and that choice is kept.
        lab = await client.post(
            "/call/owner",
            json={"tenant": "acme", "tts_engine": "sarvam", "voices": {"te-IN": "tarun_te_narration"}},
        )
        assert lab.status == 200
        engine, llm, tts = phone.call_owner.await_args.args
        assert isinstance(engine, EngineOptions)
        assert engine.voices["te-IN"] == "tarun_te_narration"
        assert (llm, tts) == (f"llm:{engine.llm_model}", "tts:sarvam")
