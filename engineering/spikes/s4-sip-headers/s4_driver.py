"""Experiment driver for brief P0-S4. Runs in the spike container on the local Docker network.

Runs experiments E-01 (header exposure), E-02 (pre-answer routing), E-07 (TLS, SRTP, codecs)
and E-10 (transfer) against the local LiveKit server and SIP service. It plays the voice worker
(joins the room, reads the headers, resolves the tenant with the real router, publishes audio to
answer) and instructs the local SIP user agents in ``sip_ua.py``. All numbers are synthetic and
no real calls are placed. Each run writes full SIP traces and results to /evidence.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from google.protobuf.duration_pb2 import Duration
from livekit import api, rtc
from livekit.protocol import room as room_proto
from livekit.protocol import sip as sip_proto
from pipeline.sip_diversion_router import (
    NoRoute,
    RouterConfig,
    SipDiversionRouter,
    TenantRoute,
    TrunkPolicy,
    TrunkRegistry,
    directory_key,
    inbound_call_from_livekit,
)
from redis.asyncio.cluster import ClusterNode, RedisCluster

PARTICIPANT_KIND_SIP = 3  # ParticipantInfo.Kind.SIP in livekit_models.proto
EVIDENCE = Path("/evidence")
LIVEKIT_SIP = "172.31.250.21:5060"
LIVEKIT_SIP_TLS = "172.31.250.43:5061"
UA_A = ("172.31.250.40", 6000)
UA_B = ("172.31.250.41", 6000)
TRUSTED_SOURCES = ["172.31.250.40/32"]
REDIS_NODES = [ClusterNode(f"172.31.250.{10 + n}", 7000 + n) for n in range(1, 7)]

# All numbers below are synthetic test values. The 040 numbers follow Doc 04's example DID.
OWNER_A = "+919849022222"
OWNER_B = "+919701100002"
UNREGISTERED = "+919000033333"
CALLER = "+919000011111"
DID_E01_ALL = "+914047362900"
DID_E01_MAP = "+914047362901"
DID_E02 = "+914047362902"
DID_RING = "+914047362903"
DID_RING_480 = "+914047362906"
DID_E07_ALLOW = "+914047362904"
DID_E07_SRTP = "+914047362905"
DID_E10 = "+914047362907"
DID_DEDICATED_B = "+918065585149"
HUMAN_NUMBER = "+919555566666"

TENANT_A = "11111111-1111-4111-8111-111111111111"
TENANT_B = "22222222-2222-4222-8222-222222222222"
FG_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
FG_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
PROSODY = json.dumps(
    {
        "speed": 1.04,
        "warmth_pitch": 78,
        "code_switch_ratio": 65,
        "backchannel_enabled": True,
        "breathing_pauses": True,
    }
)
EXPLICIT_MAP = {
    "Diversion": "arohha.sip.diversion.first",
    "History-Info": "arohha.sip.history_info.first",
    "X-Test-Map": "arohha.x_test",
}


def log(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = fraction * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def write_evidence(name: str, payload: Any) -> None:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / name).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    log(f"wrote {name}")


def first_lines(trace: list[dict[str, Any]]) -> list[str]:
    return [f"{entry['dir']} {entry['text'].split(chr(13))[0]}" for entry in trace]


async def ua_call(ua: tuple[str, int], payload: dict[str, Any], wait_seconds: float = 90.0) -> dict[str, Any]:
    reader, writer = await asyncio.wait_for(asyncio.open_connection(*ua), timeout=5)
    try:
        writer.write((json.dumps(payload) + "\n").encode())
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout=wait_seconds)
        if not line:
            raise RuntimeError("user agent closed the control connection without replying")
        return json.loads(line)
    finally:
        writer.close()


@dataclass
class Worker:
    """What a voice worker does for one call: join, read headers, then answer or end the call."""

    room_name: str
    sip_identity: str
    room: rtc.Room
    joined_ms: float
    silence_task: asyncio.Task[None] | None = None

    async def read_headers_rpc(self) -> dict[str, Any]:
        started = time.perf_counter()
        raw = await self.room.local_participant.perform_rpc(
            destination_identity=self.sip_identity,
            method="lk.sip.GetRemoteHeaders",
            payload=json.dumps({}),
            response_timeout=5.0,
        )
        elapsed = (time.perf_counter() - started) * 1000
        parsed = json.loads(raw)
        return {"headers": parsed.get("headers", {}), "rpc_ms": elapsed, "raw": raw}

    def attributes(self) -> dict[str, str]:
        participant = self.room.remote_participants.get(self.sip_identity)
        return dict(participant.attributes) if participant else {}

    async def publish_audio(self) -> float:
        """Publish a real audio track. The SIP bridge answers once it subscribes to one."""
        started = time.perf_counter()
        source = rtc.AudioSource(48000, 1, queue_size_ms=200)
        track = rtc.LocalAudioTrack.create_audio_track("worker-audio", source)
        options = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        await self.room.local_participant.publish_track(track, options)
        elapsed = (time.perf_counter() - started) * 1000

        async def feed_silence() -> None:
            frame = rtc.AudioFrame.create(48000, 1, 480)
            while True:
                await source.capture_frame(frame)

        self.silence_task = asyncio.create_task(feed_silence())
        return elapsed

    async def end_call_rpc(self) -> dict[str, Any]:
        started = time.perf_counter()
        response = await self.room.local_participant.perform_rpc(
            destination_identity=self.sip_identity,
            method="lk.sip.EndCall",
            payload=json.dumps({}),
            response_timeout=5.0,
        )
        return {"response": response, "rpc_ms": (time.perf_counter() - started) * 1000}

    async def leave(self) -> None:
        if self.silence_task is not None:
            self.silence_task.cancel()
        await self.room.disconnect()


class Harness:
    # The local stack has only 10 RTP ports and LiveKit holds a call's ports for about 30 seconds
    # after it ends (seen as "failed to listen on udp port"). Spacing calls out avoids that.
    pace_seconds = 6.5

    def __init__(self) -> None:
        self.http_url = os.environ["LIVEKIT_HTTP_URL"]
        self.ws_url = os.environ["LIVEKIT_WS_URL"]
        self.key = os.environ["LIVEKIT_API_KEY"]
        self.secret = os.environ["LIVEKIT_API_SECRET"]
        self.lk = api.LiveKitAPI(url=self.http_url, api_key=self.key, api_secret=self.secret)
        self.redis = RedisCluster(startup_nodes=REDIS_NODES, decode_responses=True, socket_timeout=2)
        self.created_trunks: list[str] = []
        self.created_rules: list[str] = []
        self.seen_rooms: set[str] = set()

    async def close(self) -> None:
        for rule_id in self.created_rules:
            try:
                await self.lk.sip.delete_dispatch_rule(
                    api.DeleteSIPDispatchRuleRequest(sip_dispatch_rule_id=rule_id)
                )
            except Exception as error:
                log(f"could not delete rule {rule_id}: {type(error).__name__}")
        for trunk_id in self.created_trunks:
            try:
                await self.lk.sip.delete_trunk(api.DeleteSIPTrunkRequest(sip_trunk_id=trunk_id))
            except Exception as error:
                log(f"could not delete trunk {trunk_id}: {type(error).__name__}")
        await self.lk.aclose()
        await self.redis.aclose()

    async def inbound_trunk(self, name: str, numbers: list[str], **fields: Any) -> str:
        trunk = api.SIPInboundTrunkInfo(
            name=name,
            numbers=numbers,
            allowed_addresses=fields.pop("allowed_addresses", TRUSTED_SOURCES),
            **fields,
        )
        created = await self.lk.sip.create_inbound_trunk(api.CreateSIPInboundTrunkRequest(trunk=trunk))
        self.created_trunks.append(created.sip_trunk_id)
        return created.sip_trunk_id

    async def rule(self, name: str, trunk_ids: list[str], room_prefix: str) -> str:
        rule = api.SIPDispatchRule(
            dispatch_rule_individual=api.SIPDispatchRuleIndividual(room_prefix=room_prefix)
        )
        created = await self.lk.sip.create_dispatch_rule(
            api.CreateSIPDispatchRuleRequest(
                dispatch_rule=api.SIPDispatchRuleInfo(name=name, trunk_ids=trunk_ids, rule=rule)
            )
        )
        self.created_rules.append(created.sip_dispatch_rule_id)
        return created.sip_dispatch_rule_id

    async def seed_directory(self) -> None:
        def entry(tenant: str, fact_graph: str) -> dict[str, str]:
            return {
                "tenant_id": tenant,
                "active_fact_graph_id": fact_graph,
                "cache_name": "",
                "voice_model_id": "vm_spike",
                "prosody": PROSODY,
            }

        for number, value in (
            (OWNER_A, entry(TENANT_A, FG_A)),
            (OWNER_B, entry(TENANT_B, FG_B)),
            (DID_DEDICATED_B, entry(TENANT_B, FG_B)),
        ):
            await self.redis.hset(directory_key(number), mapping=value)  # type: ignore[arg-type]
            await self.redis.expire(directory_key(number), 3600)

    async def wait_for_sip_participant(
        self, room_prefix: str, wait_seconds: float = 15.0, poll: float = 0.02
    ) -> tuple[str, Any, float]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait_seconds
        while loop.time() < deadline:
            rooms = await self.lk.room.list_rooms(room_proto.ListRoomsRequest())
            for room in rooms.rooms:
                if room.name.startswith(room_prefix) and room.name not in self.seen_rooms:
                    listing = await self.lk.room.list_participants(
                        room_proto.ListParticipantsRequest(room=room.name)
                    )
                    for participant in listing.participants:
                        if int(participant.kind) == PARTICIPANT_KIND_SIP:
                            self.seen_rooms.add(room.name)
                            return room.name, participant, time.time()
            await asyncio.sleep(poll)
        raise TimeoutError(f"no SIP participant appeared for prefix {room_prefix}")

    def token(self, room_name: str, identity: str) -> str:
        grants = api.VideoGrants(
            room_join=True, room=room_name, can_publish=True, can_subscribe=True, can_publish_data=True
        )
        return api.AccessToken(self.key, self.secret).with_identity(identity).with_grants(grants).to_jwt()

    async def join_as_worker(self, room_name: str, sip_identity: str, wait_for_remote: bool = True) -> Worker:
        started = time.perf_counter()
        room = rtc.Room()
        await room.connect(self.ws_url, self.token(room_name, f"worker-{room_name[-8:]}"))
        joined_ms = (time.perf_counter() - started) * 1000
        if wait_for_remote:
            for _ in range(200):
                if sip_identity in room.remote_participants:
                    break
                await asyncio.sleep(0.01)
        return Worker(room_name=room_name, sip_identity=sip_identity, room=room, joined_ms=joined_ms)

    def router(
        self, trunk_ids: list[str], shared: list[str], *, trust_headers: bool = True
    ) -> SipDiversionRouter:
        policies = [
            TrunkPolicy(trunk_id=trunk_id, provider="PLIVO", trust_forwarding_headers=trust_headers)
            for trunk_id in trunk_ids
        ]
        return SipDiversionRouter(
            self.redis,  # type: ignore[arg-type]
            TrunkRegistry(policies),
            shared_ingress_numbers=shared,
            config=RouterConfig(lookup_timeout_seconds=0.5, total_budget_seconds=2.0),
        )


# ---------------------------------------------------------------------------------------------
# E-01: header exposure
# ---------------------------------------------------------------------------------------------

HISTORY_FULL = (
    "<sip:+919849022222@ims.airtel.in;user=phone?Reason=SIP%3Bcause%3D486>;index=1,"
    "<sip:+914047362900@ims.airtel.in;user=phone>;index=1.1;mp=1"
)

E01_SCENARIOS: list[dict[str, Any]] = [
    {
        "name": "diversion_one_line_tel",
        "headers": [["Diversion", f"<tel:{OWNER_A}>;reason=no-answer;counter=1"]],
        "expect_tenant": TENANT_A,
    },
    {
        "name": "diversion_one_line_sip",
        "headers": [["Diversion", f"<sip:{OWNER_A}@10.50.1.12>;reason=no-answer;counter=1"]],
        "expect_tenant": TENANT_A,
    },
    {
        "name": "diversion_two_lines_original_number_on_bottom_line",
        "headers": [
            ["Diversion", f"<tel:{OWNER_B}>;reason=user-busy;counter=1"],
            ["Diversion", f"<tel:{OWNER_A}>;reason=no-answer;counter=1"],
        ],
        "expect_tenant": TENANT_A,
    },
    {
        "name": "diversion_comma_separated_one_line",
        "headers": [["Diversion", f"<tel:{OWNER_B}>;reason=user-busy, <tel:{OWNER_A}>;reason=no-answer"]],
        "expect_tenant": TENANT_A,
    },
    {
        "name": "history_info_one_line_doc04_example",
        "headers": [["History-Info", f"<sip:{OWNER_A}@ims.airtel.in?Reason=SIP%3Bcause%3D486>;index=1"]],
        "expect_tenant": TENANT_A,
    },
    {
        "name": "history_info_comma_separated_with_ingress_entry",
        "headers": [["History-Info", HISTORY_FULL]],
        "expect_tenant": TENANT_A,
    },
    {
        "name": "history_info_two_lines_original_on_first_line",
        "headers": [
            ["History-Info", f"<sip:{OWNER_A}@ims.airtel.in?Reason=SIP%3Bcause%3D486>;index=1"],
            ["History-Info", f"<sip:{DID_E01_ALL}@ims.airtel.in;user=phone>;index=1.1;mp=1"],
        ],
        "expect_tenant": TENANT_A,
    },
    {
        "name": "history_info_two_lines_original_on_last_line",
        "headers": [
            ["History-Info", f"<sip:{DID_E01_ALL}@ims.airtel.in;user=phone>;index=1.1;mp=1"],
            ["History-Info", f"<sip:{OWNER_A}@ims.airtel.in?Reason=SIP%3Bcause%3D486>;index=1"],
        ],
        "expect_tenant": TENANT_A,
    },
    {
        "name": "diversion_and_history_info_together",
        "headers": [
            ["Diversion", f"<tel:{OWNER_A}>;reason=no-answer"],
            ["History-Info", f"<sip:{OWNER_B}@x>;index=1"],
        ],
        "expect_tenant": TENANT_A,
    },
    {
        "name": "national_format_diversion",
        "headers": [["Diversion", "<sip:09849022222@ims.jio.com;user=phone>;reason=no-answer"]],
        "expect_tenant": TENANT_A,
    },
    {
        "name": "forged_attribute_name_headers",
        "headers": [
            ["Diversion", f"<tel:{OWNER_A}>;reason=no-answer"],
            ["sip.trunkID", "ST_FORGED"],
            ["sip.phoneNumber", "+910000000000"],
            ["X-Test-Map", "x-header-value"],
        ],
        "expect_tenant": TENANT_A,
    },
    {
        "name": "no_forwarding_headers",
        "headers": [],
        "expect_tenant": None,
    },
]

INTERESTING_ATTRIBUTES = (
    "sip.h.diversion",
    "sip.h.history-info",
    "arohha.sip.diversion.first",
    "arohha.sip.history_info.first",
    "arohha.x_test",
    "sip.trunkID",
    "sip.phoneNumber",
    "sip.trunkPhoneNumber",
    "sip.callStatus",
    "sip.callID",
    "sip.ruleID",
)


async def e01_one(
    h: Harness,
    scenario: dict[str, Any],
    to_number: str,
    prefix: str,
    router: SipDiversionRouter,
) -> dict[str, Any]:
    log(f"E-01 {scenario['name']} -> {to_number}")
    invite: dict[str, Any] = {
        "action": "invite",
        "target": LIVEKIT_SIP,
        "from": CALLER,
        "to": to_number,
        "extra_headers": scenario["headers"],
        "timeout_s": 25,
        "hold_s": 1,
        "codecs": ["PCMA", "PCMU"],
    }
    call_task = asyncio.create_task(ua_call(UA_A, invite))
    room_name, participant, _seen_at = await h.wait_for_sip_participant(prefix)
    server_attrs = dict(participant.attributes)
    worker = await h.join_as_worker(room_name, participant.identity)
    rtc_attrs = worker.attributes()
    rpc = await worker.read_headers_rpc()
    call = inbound_call_from_livekit(rtc_attrs or server_attrs, rpc["headers"])
    decision = await router.resolve(call)
    ended = await worker.end_call_rpc()
    ua_result = await call_task
    await worker.leave()
    result: dict[str, Any] = {
        "scenario": scenario["name"],
        "to": to_number,
        "sent_headers": scenario["headers"],
        "room": room_name,
        "sip_identity": participant.identity,
        "sip_participant_kind": int(participant.kind),
        "attributes_seen_by_server_api": {
            k: server_attrs.get(k) for k in INTERESTING_ATTRIBUTES if k in server_attrs
        },
        "all_sip_h_attributes_server_api": {k: v for k, v in server_attrs.items() if k.startswith("sip.h.")},
        "all_attribute_names_seen_by_server_api": sorted(server_attrs.keys()),
        "attributes_seen_by_worker": {k: rtc_attrs.get(k) for k in INTERESTING_ATTRIBUTES if k in rtc_attrs},
        "rpc_GetRemoteHeaders_raw": rpc["raw"],
        "rpc_ms": round(rpc["rpc_ms"], 2),
        "worker_join_ms": round(worker.joined_ms, 2),
        "router_input": {
            "trunk_id": call.trunk_id,
            "called_number": call.called_number,
            "diversion_lines": call.headers.diversion,
            "history_info_lines": call.headers.history_info,
        },
        "router_decision": _decision_dict(decision),
        "end_call_rpc": ended,
        "ua_summary": ua_result["summary"],
        "sip_trace": ua_result["trace"],
        "expect_tenant": scenario["expect_tenant"],
    }
    tenant = decision.tenant_id if isinstance(decision, TenantRoute) else None
    result["routed_as_expected"] = tenant == scenario["expect_tenant"]
    return result


def _decision_dict(decision: TenantRoute | NoRoute) -> dict[str, Any]:
    if isinstance(decision, TenantRoute):
        return {
            "kind": "route",
            "tenant_id": decision.tenant_id,
            "source": decision.source,
            "matched_number": decision.matched_number,
            "diverted_from_e164": decision.diverted_from_e164,
            "diversion_reason": decision.diversion_reason,
            "trusted_source": decision.trusted_source,
            "forwarding_numbers": decision.forwarding_numbers,
            "anomalies": decision.anomalies,
            "lookups": decision.lookups,
            "elapsed_ms": round(decision.elapsed_ms, 3),
        }
    return {
        "kind": "no_route",
        "reason": decision.reason,
        "anomalies": decision.anomalies,
        "lookups": decision.lookups,
        "elapsed_ms": round(decision.elapsed_ms, 3),
    }


async def create_trunk_or_record_refusal(
    h: Harness, name: str, number: str, include_headers: int, findings: dict[str, Any]
) -> str:
    """Create a trunk with the non-X- map. If LiveKit refuses it, that refusal is itself the finding."""
    try:
        trunk_id = await h.inbound_trunk(
            name, [number], include_headers=include_headers, headers_to_attributes=EXPLICIT_MAP
        )
        findings[name] = "accepted a headers_to_attributes map with non-X- names"
        return trunk_id
    except Exception as error:
        findings[name] = f"refused non-X- map: {type(error).__name__}: {error}"
        log(f"E-01 {name}: {findings[name]}")
        return await h.inbound_trunk(
            name,
            [number],
            include_headers=include_headers,
            headers_to_attributes={"X-Test-Map": "arohha.x_test"},
        )


async def run_e01(h: Harness) -> None:
    await h.seed_directory()
    trunk_creation_findings: dict[str, Any] = {}
    trunk_all = await create_trunk_or_record_refusal(
        h, "s4-e01-all-headers", DID_E01_ALL, api.SIP_ALL_HEADERS, trunk_creation_findings
    )
    trunk_map = await create_trunk_or_record_refusal(
        h, "s4-e01-explicit-map-only", DID_E01_MAP, api.SIP_NO_HEADERS, trunk_creation_findings
    )
    prefix_all = "s4e01all-"
    prefix_map = "s4e01map-"
    await h.rule("s4-e01-all", [trunk_all], prefix_all)
    await h.rule("s4-e01-map", [trunk_map], prefix_map)
    router = h.router([trunk_all, trunk_map], [DID_E01_ALL, DID_E01_MAP])
    results: list[dict[str, Any]] = []
    for scenario in E01_SCENARIOS:
        try:
            results.append(await e01_one(h, scenario, DID_E01_ALL, prefix_all, router))
        except Exception:
            log(traceback.format_exc())
            results.append({"scenario": scenario["name"], "error": traceback.format_exc()})
        await asyncio.sleep(h.pace_seconds)
    for scenario in (E01_SCENARIOS[0], E01_SCENARIOS[2], E01_SCENARIOS[6]):
        map_only = dict(scenario)
        map_only["name"] = f"explicit_map_only__{scenario['name']}"
        try:
            results.append(await e01_one(h, map_only, DID_E01_MAP, prefix_map, router))
        except Exception:
            log(traceback.format_exc())
            results.append({"scenario": map_only["name"], "error": traceback.format_exc()})
        await asyncio.sleep(h.pace_seconds)
    # Same DID from an address that is not on the trunk's allow-list: must never reach a worker.
    forged: dict[str, Any] = {"scenario": "forged_source_address_ua_b"}
    try:
        reply = await ua_call(
            UA_B,
            {
                "action": "invite",
                "target": LIVEKIT_SIP,
                "from": CALLER,
                "to": DID_E01_ALL,
                "extra_headers": [["Diversion", f"<tel:{OWNER_A}>;reason=no-answer"]],
                "timeout_s": 10,
            },
        )
        forged["ua_summary"] = reply["summary"]
        forged["sip_trace"] = reply["trace"]
        listing = await h.lk.room.list_rooms(room_proto.ListRoomsRequest())
        forged["rooms_after"] = [room.name for room in listing.rooms if room.name.startswith("s4e01")]
    except Exception:
        forged["error"] = traceback.format_exc()
    results.append(forged)
    results.append({"trunk_creation_findings": trunk_creation_findings})
    write_evidence("e01_header_exposure.json", results)
    for item in results:
        name = item.get("scenario")
        if "error" in item:
            log(f"E-01 {name}: ERROR")
            continue
        decision = item.get("router_decision", {})
        log(
            f"E-01 {name}: tenant={decision.get('tenant_id')} source={decision.get('source')} "
            f"reason={decision.get('reason')} as_expected={item.get('routed_as_expected')}"
        )


# ---------------------------------------------------------------------------------------------
# E-02: pre-answer routing and timing
# ---------------------------------------------------------------------------------------------


async def e02_answered_call(
    h: Harness, prefix: str, router: SipDiversionRouter, hold_ms: float, keep_trace: bool = False
) -> dict[str, Any]:
    invite = {
        "action": "invite",
        "target": LIVEKIT_SIP,
        "from": CALLER,
        "to": DID_E02,
        "extra_headers": [["Diversion", f"<tel:{OWNER_A}>;reason=no-answer"]],
        "timeout_s": 25,
        "hold_s": 0.5,
        "codecs": ["PCMA", "PCMU"],
    }
    call_task = asyncio.create_task(ua_call(UA_A, invite))
    room_name, participant, seen_at = await h.wait_for_sip_participant(prefix)
    worker = await h.join_as_worker(room_name, participant.identity)
    join_finished_at = time.time()
    rpc = await worker.read_headers_rpc()
    call = inbound_call_from_livekit(worker.attributes() or dict(participant.attributes), rpc["headers"])
    decision = await router.resolve(call)
    resolved_at = time.time()
    await asyncio.sleep(hold_ms / 1000)
    publish_started_at = time.time()
    publish_ms = await worker.publish_audio()
    published_at = time.time()
    ua_result = await call_task
    await worker.leave()
    summary = ua_result["summary"]
    invite_sent = summary["invite_sent_at"]
    final_at = summary["final_at"]
    first_180 = summary["first_180_at"]
    return {
        "room": room_name,
        "final_status": summary["final_status"],
        "n_180": summary["n_180"],
        "codec": summary.get("codec_selected"),
        "outcome": summary.get("outcome"),
        "rtp_packets_received_by_ua": summary.get("rtp_packets_received"),
        "decision": _decision_dict(decision),
        "answered_before_publish": final_at is not None and final_at < publish_started_at,
        "ms": {
            "invite_to_100": _ms(summary["first_100_at"], invite_sent),
            "invite_to_first_180": _ms(first_180, invite_sent),
            "invite_to_sip_participant_visible_in_api": _ms(seen_at, invite_sent),
            "worker_join_room": round(worker.joined_ms, 2),
            "invite_to_worker_joined": _ms(join_finished_at, invite_sent),
            "rpc_get_remote_headers": round(rpc["rpc_ms"], 2),
            "router_resolve_real_redis": round(decision.elapsed_ms, 3),
            "invite_to_tenant_resolved": _ms(resolved_at, invite_sent),
            "publish_call_duration": round(publish_ms, 2),
            "publish_started_to_200_ok": _ms(final_at, publish_started_at),
            "invite_to_200_ok": _ms(final_at, invite_sent),
            "ring_held_first_180_to_200": _ms(final_at, first_180),
        },
        "published_at": published_at,
        "sip_trace": ua_result["trace"] if keep_trace else None,
    }


def _ms(end: float | None, start: float | None) -> float | None:
    if end is None or start is None:
        return None
    return round((end - start) * 1000, 2)


def timing_table(records: list[dict[str, Any]]) -> dict[str, dict[str, float | int]]:
    table: dict[str, dict[str, float | int]] = {}
    keys = list(records[0]["ms"].keys())
    for key in keys:
        values = [r["ms"][key] for r in records if r["ms"][key] is not None]
        if not values:
            continue
        table[key] = {
            "n": len(values),
            "p50_ms": round(percentile(values, 0.5), 2),
            "p95_ms": round(percentile(values, 0.95), 2),
            "min_ms": round(min(values), 2),
            "max_ms": round(max(values), 2),
            "mean_ms": round(statistics.fmean(values), 2),
        }
    return table


async def run_e02(h: Harness, n_timed: int) -> None:
    await h.seed_directory()
    trunk = await h.inbound_trunk(
        "s4-e02", [DID_E02], include_headers=api.SIP_ALL_HEADERS, headers_to_attributes=EXPLICIT_MAP
    )
    prefix = "s4e02-"
    await h.rule("s4-e02", [trunk], prefix)
    router = h.router([trunk], [DID_E02])
    # Timed runs with a short hold, then a few with a longer hold to show repeated ringing.
    results: dict[str, Any] = {"timed_runs": [], "held_runs": []}
    for iteration in range(n_timed):
        try:
            record = await e02_answered_call(h, prefix, router, hold_ms=0)
            results["timed_runs"].append(record)
            log(
                f"E-02 timed {iteration + 1}/{n_timed}: {record['final_status']} "
                f"{record['ms']['invite_to_200_ok']} ms"
            )
        except Exception:
            log(traceback.format_exc())
            results.setdefault("errors", []).append(traceback.format_exc())
        await asyncio.sleep(h.pace_seconds)
    for _ in range(3):
        try:
            record = await e02_answered_call(h, prefix, router, hold_ms=2200)
            results["held_runs"].append(record)
        except Exception:
            results.setdefault("errors", []).append(traceback.format_exc())
        await asyncio.sleep(h.pace_seconds)
    # Ending the call during ringing, the real no-tenant path: worker resolves, finds nothing, ends it.
    end_during_ring: dict[str, Any] = {}
    try:
        invite = {
            "action": "invite",
            "target": LIVEKIT_SIP,
            "from": CALLER,
            "to": DID_E02,
            "extra_headers": [["Diversion", f"<tel:{UNREGISTERED}>;reason=no-answer"]],
            "timeout_s": 15,
        }
        call_task = asyncio.create_task(ua_call(UA_A, invite))
        room_name, participant, _ = await h.wait_for_sip_participant(prefix)
        worker = await h.join_as_worker(room_name, participant.identity)
        rpc = await worker.read_headers_rpc()
        call = inbound_call_from_livekit(worker.attributes() or dict(participant.attributes), rpc["headers"])
        decision = await router.resolve(call)
        end_started = time.time()
        rpc_result = await worker.end_call_rpc()
        ua_result = await call_task
        await worker.leave()
        end_during_ring = {
            "router_decision": _decision_dict(decision),
            "end_call_rpc": rpc_result,
            "ua_final_status": ua_result["summary"]["final_status"],
            "ua_final_reason": ua_result["summary"]["final_reason"],
            "end_rpc_to_final_status_ms": _ms(ua_result["summary"]["final_at"], end_started),
            "sip_trace": ua_result["trace"],
            "first_lines": first_lines(ua_result["trace"]),
        }
    except Exception:
        end_during_ring = {"error": traceback.format_exc()}
    results["lk_sip_endcall_during_ringing_no_tenant"] = end_during_ring
    await asyncio.sleep(h.pace_seconds)
    # Ringing timeout: no worker ever joins. Default status, then a configured status.
    results["ringing_timeout"] = await e02_ringing_timeouts(h)
    if results["timed_runs"]:
        results["timing_summary"] = timing_table(results["timed_runs"])
        results["counts"] = {
            "timed_runs": len(results["timed_runs"]),
            "answered_200": sum(1 for r in results["timed_runs"] if r["final_status"] == 200),
            "answered_before_publish": sum(1 for r in results["timed_runs"] if r["answered_before_publish"]),
            "routed": sum(1 for r in results["timed_runs"] if r["decision"]["kind"] == "route"),
        }
    write_evidence("e02_pre_answer_routing.json", results)
    log(f"E-02 timing summary: {json.dumps(results.get('timing_summary', {}), indent=2)}")
    log(f"E-02 counts: {results.get('counts')}")
    if results["held_runs"]:
        log(
            f"E-02 held runs n_180 per call: {[r['n_180'] for r in results['held_runs']]}, "
            f"statuses {[r['final_status'] for r in results['held_runs']]}"
        )
    log(
        f"E-02 EndCall during ringing: status={end_during_ring.get('ua_final_status')} "
        f"reason={end_during_ring.get('ua_final_reason')}"
    )
    log(f"E-02 ringing timeout: {json.dumps(results['ringing_timeout'], indent=2)}")


async def run_e02_trace(h: Harness) -> None:
    """One answered call with a two-second hold, keeping the complete SIP trace as evidence."""
    await h.seed_directory()
    trunk = await h.inbound_trunk(
        "s4-e02-trace", [DID_E02], include_headers=api.SIP_ALL_HEADERS, headers_to_attributes=EXPLICIT_MAP
    )
    prefix = "s4e02trace-"
    await h.rule("s4-e02-trace", [trunk], prefix)
    router = h.router([trunk], [DID_E02])
    record = await e02_answered_call(h, prefix, router, hold_ms=2000, keep_trace=True)
    write_evidence("e02_sip_trace_held_call.json", record)
    log(
        f"E-02 trace call: status={record['final_status']} n_180={record['n_180']} "
        f"ms={json.dumps(record['ms'])}"
    )
    log("E-02 trace lines: " + " | ".join(first_lines(record["sip_trace"])))


async def e02_ringing_timeouts(h: Harness) -> dict[str, Any]:
    out: dict[str, Any] = {}
    trunk_default = await h.inbound_trunk(
        "s4-ring-default",
        [DID_RING],
        include_headers=api.SIP_ALL_HEADERS,
        ringing_timeout=Duration(seconds=2),
    )
    trunk_480 = await h.inbound_trunk(
        "s4-ring-480",
        [DID_RING_480],
        include_headers=api.SIP_ALL_HEADERS,
        ringing_timeout=Duration(seconds=2),
        ringing_timeout_status=api.SIP_STATUS_TEMPORARILY_UNAVAILABLE,
    )
    await h.rule("s4-ring-default", [trunk_default], "s4ring1-")
    await h.rule("s4-ring-480", [trunk_480], "s4ring2-")
    for label, did in (("default_status", DID_RING), ("configured_480", DID_RING_480)):
        try:
            started = time.time()
            reply = await ua_call(
                UA_A,
                {"action": "invite", "target": LIVEKIT_SIP, "from": CALLER, "to": did, "timeout_s": 15},
            )
            summary = reply["summary"]
            out[label] = {
                "final_status": summary["final_status"],
                "final_reason": summary["final_reason"],
                "seconds_to_final": round(summary["final_at"] - summary["invite_sent_at"], 2)
                if summary["final_at"]
                else None,
                "n_180": summary["n_180"],
                "first_lines": first_lines(reply["trace"]),
                "elapsed_s": round(time.time() - started, 2),
            }
        except Exception:
            out[label] = {"error": traceback.format_exc()}
        await asyncio.sleep(h.pace_seconds)
    return out


# ---------------------------------------------------------------------------------------------
# E-07: TLS listener, SRTP, codecs
# ---------------------------------------------------------------------------------------------


async def tls_handshake_inspection() -> dict[str, Any]:
    """Run openssl s_client against the TLS port and look for a CertificateRequest message."""
    results: dict[str, Any] = {}
    for version_flag in ("-tls1_2", "-tls1_3"):
        process = await asyncio.create_subprocess_exec(
            "openssl",
            "s_client",
            "-connect",
            LIVEKIT_SIP_TLS,
            version_flag,
            "-msg",
            "-state",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        stdout, _ = await asyncio.wait_for(process.communicate(input=b"Q\n"), timeout=20)
        text = stdout.decode("utf-8", errors="replace")
        handshake_lines = [line.strip() for line in text.splitlines() if "Handshake" in line]
        results[version_flag] = {
            "certificate_request_seen": any("CertificateRequest" in line for line in handshake_lines),
            "handshake_messages": handshake_lines,
            "verify_summary": [
                line.strip()
                for line in text.splitlines()
                if "Verification" in line or "verify return" in line.lower()
            ][:6],
            "server_certificate_subject": [
                line.strip() for line in text.splitlines() if line.strip().startswith(("subject=", "issuer="))
            ][:4],
            "cipher_line": [line.strip() for line in text.splitlines() if "Cipher" in line][:4],
        }
    return results


async def run_call_with_worker(
    h: Harness, invite: dict[str, Any], prefix: str, ua: tuple[str, int] = UA_A
) -> dict[str, Any]:
    call_task = asyncio.create_task(ua_call(ua, invite))
    wait_task = asyncio.create_task(
        h.wait_for_sip_participant(prefix, wait_seconds=float(invite.get("timeout_s", 20)))
    )
    await asyncio.wait({call_task, wait_task}, return_when=asyncio.FIRST_COMPLETED)
    if call_task.done() and not wait_task.done():
        # The call ended (rejected or failed) before any room participant appeared.
        wait_task.cancel()
        return call_task.result()
    room_name, participant, _ = wait_task.result()
    worker = await h.join_as_worker(room_name, participant.identity)
    await worker.publish_audio()
    result = await call_task
    await worker.leave()
    return result


async def e07_call(
    h: Harness, label: str, target: str, transport: str, to_number: str, prefix: str, **extra: Any
) -> dict[str, Any]:
    invite: dict[str, Any] = {
        "action": "invite",
        "target": target,
        "from": CALLER,
        "to": to_number,
        "transport": transport,
        "timeout_s": 20,
        "hold_s": 0.5,
        "extra_headers": [["Diversion", f"<tel:{OWNER_A}>;reason=no-answer"]],
    }
    invite.update(extra)
    await asyncio.sleep(h.pace_seconds)
    try:
        reply = await run_call_with_worker(h, invite, prefix)
    except Exception:
        return {"label": label, "error": traceback.format_exc()}
    if not reply.get("ok", True) and "summary" not in reply:
        return {"label": label, "error": reply.get("error")}
    summary = reply["summary"]
    return {
        "label": label,
        "transport": transport,
        "final_status": summary["final_status"],
        "final_reason": summary["final_reason"],
        "codec_selected": summary.get("codec_selected"),
        "answer_sdp": summary.get("answer_sdp"),
        "tls": summary.get("tls"),
        "outcome": summary.get("outcome"),
        "first_lines": first_lines(reply["trace"]),
        "sip_trace": reply["trace"],
    }


async def run_e07(h: Harness) -> None:
    await h.seed_directory()
    trunk_allow = await h.inbound_trunk("s4-e07-allow", [DID_E07_ALLOW], include_headers=api.SIP_ALL_HEADERS)
    trunk_srtp = await h.inbound_trunk(
        "s4-e07-srtp",
        [DID_E07_SRTP],
        include_headers=api.SIP_ALL_HEADERS,
        media=api.SIPMediaConfig(encryption=api.SIP_MEDIA_ENCRYPT_REQUIRE),
    )
    prefix_allow = "s4e07a-"
    prefix_srtp = "s4e07s-"
    await h.rule("s4-e07a", [trunk_allow], prefix_allow)
    await h.rule("s4-e07s", [trunk_srtp], prefix_srtp)
    results: dict[str, Any] = {}
    results["tls_handshake_inspection"] = await tls_handshake_inspection()
    log("E-07 TLS handshake inspection done")
    results["tls_call_pcma_pcmu"] = await e07_call(
        h, "tls_call", LIVEKIT_SIP_TLS, "tls", DID_E07_ALLOW, prefix_allow, codecs=["PCMA", "PCMU"]
    )
    log(f"E-07 TLS call: {results['tls_call_pcma_pcmu'].get('final_status')}")
    results["srtp_required_sdes_offer_over_tls"] = await e07_call(
        h,
        "srtp_required_with_crypto",
        LIVEKIT_SIP_TLS,
        "tls",
        DID_E07_SRTP,
        prefix_srtp,
        srtp=True,
        codecs=["PCMA"],
        send_rtp=False,
    )
    log(
        "E-07 SRTP required with SDES offer: "
        f"{results['srtp_required_sdes_offer_over_tls'].get('final_status')}"
    )
    results["srtp_required_plain_offer_over_tls"] = await e07_call(
        h,
        "srtp_required_no_crypto",
        LIVEKIT_SIP_TLS,
        "tls",
        DID_E07_SRTP,
        prefix_srtp,
        srtp=False,
        codecs=["PCMA"],
    )
    log(
        "E-07 SRTP required with plain offer: "
        f"{results['srtp_required_plain_offer_over_tls'].get('final_status')}"
    )
    # Codec selection over plain SIP on the main service.
    for label, codecs in (
        ("pcma_only", ["PCMA"]),
        ("pcmu_only", ["PCMU"]),
        ("g722_pcmu_pcma", ["G722", "PCMU", "PCMA"]),
        ("pcmu_pcma_offer", ["PCMU", "PCMA"]),
        ("pcma_pcmu_offer", ["PCMA", "PCMU"]),
    ):
        results[f"codec_{label}"] = await e07_call(
            h, label, LIVEKIT_SIP, "udp", DID_E07_ALLOW, prefix_allow, codecs=codecs
        )
        log(
            f"E-07 codec {label}: selected={results[f'codec_{label}'].get('codec_selected')} "
            f"status={results[f'codec_{label}'].get('final_status')}"
        )
    # Mutual TLS: a client certificate is not asked for (checked above); record the claim.
    write_evidence("e07_security_codecs.json", results)


# ---------------------------------------------------------------------------------------------
# E-10: transfer and bridge
# ---------------------------------------------------------------------------------------------


async def run_e10(h: Harness) -> None:
    await h.seed_directory()
    trunk = await h.inbound_trunk("s4-e10", [DID_E10], include_headers=api.SIP_ALL_HEADERS)
    prefix = "s4e10-"
    await h.rule("s4-e10", [trunk], prefix)
    results: dict[str, Any] = {}

    # REFER: the caller is on UA A; the worker transfers the call to the human's number.
    invite = {
        "action": "invite",
        "target": LIVEKIT_SIP,
        "from": CALLER,
        "to": DID_E10,
        "timeout_s": 30,
        "hold_s": 8,
        "accept_refer": True,
        "codecs": ["PCMA", "PCMU"],
    }
    call_task = asyncio.create_task(ua_call(UA_A, invite))
    room_name, participant, _ = await h.wait_for_sip_participant(prefix)
    worker = await h.join_as_worker(room_name, participant.identity)
    await worker.publish_audio()
    await asyncio.sleep(1.5)
    transfer_result: dict[str, Any] = {}
    transfer_target = f"sip:{HUMAN_NUMBER}@172.31.250.41:5062"
    started = time.time()
    try:
        await h.lk.sip.transfer_sip_participant(
            sip_proto.TransferSIPParticipantRequest(
                room_name=room_name,
                participant_identity=participant.identity,
                transfer_to=transfer_target,
                play_dialtone=False,
            )
        )
        transfer_result["api_returned"] = "ok"
    except Exception as error:
        transfer_result["api_returned"] = f"error: {type(error).__name__}: {error}"
    transfer_result["api_call_ms"] = _ms(time.time(), started)
    transfer_result["transfer_to"] = transfer_target
    ua_result = await call_task
    await worker.leave()
    summary = ua_result["summary"]
    transfer_result["ua_summary"] = {
        k: summary.get(k) for k in ("final_status", "outcome", "refer", "byes_received", "codec_selected")
    }
    transfer_result["first_lines"] = first_lines(ua_result["trace"])
    transfer_result["sip_trace"] = ua_result["trace"]
    refer_requests = [
        entry["text"]
        for entry in ua_result["trace"]
        if entry["dir"] == "rx" and entry["text"].startswith("REFER")
    ]
    transfer_result["refer_request_seen"] = len(refer_requests) > 0
    transfer_result["refer_to_header"] = next(
        (
            line
            for text in refer_requests
            for line in text.split("\r\n")
            if line.lower().startswith("refer-to:")
        ),
        None,
    )
    results["e10_refer_transfer"] = transfer_result
    log(
        f"E-10 REFER: api={transfer_result['api_returned']} "
        f"refer_seen={transfer_result['refer_request_seen']} "
        f"refer_to={transfer_result['refer_to_header']}"
    )

    await asyncio.sleep(h.pace_seconds)
    # Bridge: a second SIP leg dialled by LiveKit to the human, in the same room as the caller.
    outbound = await h.lk.sip.create_outbound_trunk(
        api.CreateSIPOutboundTrunkRequest(
            trunk=api.SIPOutboundTrunkInfo(
                name="s4-e10-outbound",
                address="172.31.250.41:5062",
                numbers=[DID_E10],
                transport=sip_proto.SIPTransport.SIP_TRANSPORT_UDP,
            )
        )
    )
    h.created_trunks.append(outbound.sip_trunk_id)
    await ua_call(UA_B, {"action": "arm_uas", "answer_after_s": 0.4, "hold_s": 6})
    invite = {
        "action": "invite",
        "target": LIVEKIT_SIP,
        "from": CALLER,
        "to": DID_E10,
        "timeout_s": 40,
        "hold_s": 12,
        "codecs": ["PCMA", "PCMU"],
    }
    call_task = asyncio.create_task(ua_call(UA_A, invite))
    room_name, participant, _ = await h.wait_for_sip_participant(prefix)
    worker = await h.join_as_worker(room_name, participant.identity)
    await worker.publish_audio()
    await asyncio.sleep(1.5)
    bridge_result: dict[str, Any] = {"human_number": HUMAN_NUMBER}
    bridge_started = time.time()
    try:
        created = await h.lk.sip.create_sip_participant(
            sip_proto.CreateSIPParticipantRequest(
                sip_trunk_id=outbound.sip_trunk_id,
                sip_call_to=HUMAN_NUMBER,
                room_name=room_name,
                participant_identity="human-bridge",
                participant_name="Human fallback",
                wait_until_answered=True,
            )
        )
        bridge_result["api_returned"] = {
            "participant_identity": created.participant_identity,
            "sip_call_id": created.sip_call_id,
        }
    except Exception as error:
        bridge_result["api_returned"] = f"error: {type(error).__name__}: {error}"
    bridge_result["create_sip_participant_ms"] = _ms(time.time(), bridge_started)
    await asyncio.sleep(1.0)
    listing = await h.lk.room.list_participants(room_proto.ListParticipantsRequest(room=room_name))
    bridge_result["room_participants"] = [
        {
            "identity": p.identity,
            "kind": int(p.kind),
            "sip_call_status": dict(p.attributes).get("sip.callStatus"),
            "sip_phone_number": dict(p.attributes).get("sip.phoneNumber"),
            "sip_trunk_phone_number": dict(p.attributes).get("sip.trunkPhoneNumber"),
        }
        for p in listing.participants
    ]
    try:
        ua_result = await asyncio.wait_for(call_task, timeout=25)
        bridge_result["caller_ua_summary"] = {
            k: ua_result["summary"].get(k)
            for k in ("final_status", "outcome", "codec_selected", "byes_received", "rtp_packets_received")
        }
        bridge_result["caller_first_lines"] = first_lines(ua_result["trace"])
    except TimeoutError:
        bridge_result["caller_ua_summary"] = "timeout"
    await worker.leave()
    await asyncio.sleep(0.5)
    uas = await ua_call(UA_B, {"action": "uas_log"})
    bridge_result["human_leg_ua_log"] = uas.get("log")
    results["e10_create_sip_participant_bridge"] = bridge_result
    log(f"E-10 bridge: api={bridge_result['api_returned']} participants={bridge_result['room_participants']}")
    write_evidence("e10_transfer_bridge.json", results)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("experiments", nargs="+", choices=["e01", "e02", "e02trace", "e07", "e10", "ping"])
    parser.add_argument("--timed-runs", type=int, default=30)
    parser.add_argument("--pace", type=float, default=6.5, help="seconds between calls (10-port local stack)")
    args = parser.parse_args()
    harness = Harness()
    harness.pace_seconds = args.pace
    try:
        if "ping" in args.experiments:
            rooms = await harness.lk.room.list_rooms(room_proto.ListRoomsRequest())
            print("rooms:", [room.name for room in rooms.rooms])
            print("redis cluster info:", await harness.redis.cluster_info())
            print(await ua_call(UA_A, {"action": "ping"}))
            print(await ua_call(UA_B, {"action": "ping"}))
        if "e01" in args.experiments:
            await run_e01(harness)
        if "e02" in args.experiments:
            await run_e02(harness, args.timed_runs)
        if "e02trace" in args.experiments:
            await run_e02_trace(harness)
        if "e07" in args.experiments:
            await run_e07(harness)
        if "e10" in args.experiments:
            await run_e10(harness)
    finally:
        await harness.close()


if __name__ == "__main__":
    asyncio.run(main())
