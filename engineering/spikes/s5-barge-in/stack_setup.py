"""Prepares the local LiveKit stack for the experiments: one inbound trunk and one direct dispatch rule.

Run against the local Docker stack only. Credentials come from the stack's generated file
(`infra/docker/.env.local-stack`, untracked). Nothing here uses a real telephone number: the DID is a harness
value the local SIP user agent dials.
"""

from __future__ import annotations

import codecs
from dataclasses import dataclass
from pathlib import Path
from typing import Final

DEFAULT_ROOM: Final = "s5-experiment-room"
DEFAULT_DID: Final = "+15550000001"
_ENV_LINE_SEPARATOR: Final = "="


@dataclass(frozen=True)
class StackCredentials:
    """The local stack's API credentials. Never printed or written out."""

    livekit_url: str
    api_key: str
    api_secret: str


def read_stack_credentials(env_file: Path, *, livekit_url: str = "ws://127.0.0.1:7880") -> StackCredentials:
    """Read the local stack's LiveKit key and secret from its generated env file."""
    raw = env_file.read_bytes()
    text = (
        raw.decode("utf-16")
        if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
        else raw.decode("utf-8-sig")
    )
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or _ENV_LINE_SEPARATOR not in stripped:
            continue
        name, _, value = stripped.partition(_ENV_LINE_SEPARATOR)
        values[name.strip()] = value.strip().strip("'\"")
    for name in ("LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"):
        if not values.get(name):
            raise ValueError(f"{name} is missing from the stack env file")
    return StackCredentials(livekit_url, values["LIVEKIT_API_KEY"], values["LIVEKIT_API_SECRET"])


async def ensure_trunk_and_dispatch(credentials: StackCredentials, *, did: str, room: str) -> tuple[str, str]:
    """Create the inbound trunk and the direct dispatch rule. Returns their ids."""
    from livekit import api

    http_url = credentials.livekit_url.replace("ws://", "http://").replace("wss://", "https://")
    client = api.LiveKitAPI(http_url, credentials.api_key, credentials.api_secret)
    try:
        trunk = await client.sip.create_sip_inbound_trunk(
            api.CreateSIPInboundTrunkRequest(
                trunk=api.SIPInboundTrunkInfo(name="arohha-s5-local", numbers=[did])
            )
        )
        rule = await client.sip.create_sip_dispatch_rule(
            api.CreateSIPDispatchRuleRequest(
                rule=api.SIPDispatchRule(dispatch_rule_direct=api.SIPDispatchRuleDirect(room_name=room)),
                trunk_ids=[trunk.sip_trunk_id],
                name="arohha-s5-local",
            )
        )
        return trunk.sip_trunk_id, rule.sip_dispatch_rule_id
    finally:
        await client.aclose()
