"""Check whether inbound SIP from this Windows host reaches LiveKit SIP over Docker's bridge network.

The stack publishes SIP on 127.0.0.1:5060 with bridge networking, not host networking. This probe
places one synthetic INVITE from the host through that published port and reports what comes back,
which source address LiveKit saw for the call, and which of the published-port paths are usable.
It creates a temporary inbound trunk and dispatch rule and deletes them afterwards.

Run with the media stack up. The LiveKit key and secret are read from the git-ignored stack file
and never printed:

    uv run --no-project --python 3.12 --with livekit-api==1.2.2 python host_sip_probe.py
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from livekit import api
from livekit.protocol import room as room_proto

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sip_ua

PARTICIPANT_KIND_SIP = 3  # ParticipantInfo.Kind.SIP in livekit_models.proto
STACK_ENV_FILE = Path(r"D:/arohaa 2.0 ai/infra/docker/.env.local-stack")
LIVEKIT_HTTP = "http://127.0.0.1:7880"
SIP_TARGET = "127.0.0.1:5060"
LOCAL_IP = "127.0.0.1"
LOCAL_SIP_PORT = 15062
LOCAL_CONTROL_PORT = 16002
DID = "+914047362999"
CALLER = "+919000011111"
# The published-port path can present different source addresses, so this temporary trunk accepts
# the private ranges Docker Desktop can use on this machine. The trunk exists only for this probe.
PROBE_ALLOWED = ["172.16.0.0/12", "192.168.0.0/16", "10.0.0.0/8", "127.0.0.0/8"]
ROOM_PREFIX = "s4hostprobe-"


async def control(payload: dict[str, Any], wait_seconds: float = 30.0) -> dict[str, Any]:
    reader, writer = await asyncio.open_connection("127.0.0.1", LOCAL_CONTROL_PORT)
    writer.write((json.dumps(payload) + "\n").encode())
    await writer.drain()
    line = await asyncio.wait_for(reader.readline(), timeout=wait_seconds)
    writer.close()
    return json.loads(line)


def stack_credentials() -> tuple[str, str]:
    """Read the two LiveKit values from the stack's env file. Never print them."""
    values: dict[str, str] = {}
    for line in STACK_ENV_FILE.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            name, _, value = line.partition("=")
            values[name.strip()] = value.strip()
    return values["LIVEKIT_API_KEY"], values["LIVEKIT_API_SECRET"]


def write_report(report: dict[str, Any]) -> None:
    output = Path(__file__).resolve().parent / "evidence" / "e01_host_published_port_probe.json"
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


async def main() -> None:
    key, secret = stack_credentials()
    lk = api.LiveKitAPI(url=LIVEKIT_HTTP, api_key=key, api_secret=secret)
    ua = sip_ua.Ua(LOCAL_IP, LOCAL_SIP_PORT, LOCAL_CONTROL_PORT, None)
    ua_task = asyncio.create_task(ua.start())
    await asyncio.sleep(0.3)

    trunk = await lk.sip.create_inbound_trunk(
        api.CreateSIPInboundTrunkRequest(
            trunk=api.SIPInboundTrunkInfo(
                name="s4-host-probe",
                numbers=[DID],
                allowed_addresses=PROBE_ALLOWED,
                include_headers=api.SIP_ALL_HEADERS,
            )
        )
    )
    rule = await lk.sip.create_dispatch_rule(
        api.CreateSIPDispatchRuleRequest(
            dispatch_rule=api.SIPDispatchRuleInfo(
                name="s4-host-probe",
                trunk_ids=[trunk.sip_trunk_id],
                rule=api.SIPDispatchRule(
                    dispatch_rule_individual=api.SIPDispatchRuleIndividual(room_prefix=ROOM_PREFIX)
                ),
            )
        )
    )
    report: dict[str, Any] = {"sip_target": SIP_TARGET, "trunk": trunk.sip_trunk_id}
    try:
        invite_task = asyncio.create_task(
            control(
                {
                    "action": "invite",
                    "target": SIP_TARGET,
                    "from": CALLER,
                    "to": DID,
                    "extra_headers": [["Diversion", "<tel:+919849022222>;reason=no-answer"]],
                    "cancel_after_s": 6,
                    "timeout_s": 12,
                    "codecs": ["PCMA", "PCMU"],
                }
            )
        )
        participant_info: dict[str, Any] = {}
        started = time.monotonic()
        while time.monotonic() - started < 10:
            rooms = await lk.room.list_rooms(room_proto.ListRoomsRequest())
            names = [room.name for room in rooms.rooms if room.name.startswith(ROOM_PREFIX)]
            if names:
                listing = await lk.room.list_participants(room_proto.ListParticipantsRequest(room=names[0]))
                sip_participants = [p for p in listing.participants if int(p.kind) == PARTICIPANT_KIND_SIP]
                if sip_participants:
                    participant = sip_participants[0]
                    participant_info = {
                        "room": names[0],
                        "identity": participant.identity,
                        "attributes": dict(participant.attributes),
                    }
                    break
            await asyncio.sleep(0.05)
        result = await invite_task
        summary = result["summary"]
        report["invite_result"] = {
            "final_status": summary["final_status"],
            "final_reason": summary["final_reason"],
            "n_100": summary["n_100"],
            "n_180": summary["n_180"],
            "outcome": summary.get("outcome"),
        }
        report["first_lines"] = [
            f"{entry['dir']} {entry['text'].splitlines()[0]}" for entry in result["trace"]
        ]
        report["full_sip_trace"] = result["trace"]
        report["sip_participant_seen"] = participant_info
    finally:
        await lk.sip.delete_dispatch_rule(
            api.DeleteSIPDispatchRuleRequest(sip_dispatch_rule_id=rule.sip_dispatch_rule_id)
        )
        await lk.sip.delete_trunk(api.DeleteSIPTrunkRequest(sip_trunk_id=trunk.sip_trunk_id))
        await lk.aclose()
        ua_task.cancel()
    write_report(report)
    print(json.dumps({k: v for k, v in report.items() if k != "full_sip_trace"}, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
