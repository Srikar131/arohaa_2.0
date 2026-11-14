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
