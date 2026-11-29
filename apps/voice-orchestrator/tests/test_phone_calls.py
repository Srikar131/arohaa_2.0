"""The parts of the phone line that need no LiveKit: the caller's number and who may call the webhook."""

from __future__ import annotations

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


async def test_call_owner_allows_24x7_self_test_outside_calling_hours(monkeypatch: pytest.MonkeyPatch) -> None:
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
