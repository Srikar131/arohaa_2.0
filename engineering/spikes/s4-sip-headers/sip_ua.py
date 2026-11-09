"""A small SIP user agent for the local experiments in brief P0-S4 (E-01, E-02, E-07, E-10).

It sends and answers plain SIP over UDP, TCP or TLS on the local Docker network, with synthetic
numbers only, and logs every message exactly as it was sent or received. A hand-written agent is
used instead of SIPp or pjsua so each test can send byte-exact header forms (repeated header
lines, comma lists, forged names) and keep a complete trace with timestamps.

Commands arrive as one JSON object per line on the control port. Run one instance in each
container with ``python sip_ua.py --ip <ip>``.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import secrets
import ssl
import struct
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

COMPACT_NAMES = {
    "v": "Via",
    "f": "From",
    "t": "To",
    "i": "Call-ID",
    "c": "Content-Type",
    "l": "Content-Length",
    "m": "Contact",
    "s": "Subject",
    "k": "Supported",
    "e": "Content-Encoding",
    "o": "Event",
    "u": "Allow-Events",
    "r": "Refer-To",
}

RTP_PAYLOAD_TYPES = {"PCMU": 0, "PCMA": 8, "G722": 9}
SILENCE_BYTE = {"PCMU": 0xFF, "PCMA": 0xD5}
T1_SECONDS = 0.5
MAX_INVITE_RETRANSMITS = 6


@dataclass
class Message:
    first_line: str
    headers: list[tuple[str, str]]
    body: str

    @property
    def is_request(self) -> bool:
        return not self.first_line.startswith("SIP/2.0")

    @property
    def status(self) -> int | None:
        return None if self.is_request else int(self.first_line.split()[1])

    @property
    def reason_phrase(self) -> str | None:
        return None if self.is_request else self.first_line.split(" ", 2)[2]

    @property
    def method(self) -> str | None:
        return self.first_line.split()[0] if self.is_request else None

    def header(self, name: str) -> str | None:
        wanted = name.lower()
        for header_name, value in self.headers:
            if header_name.lower() == wanted:
                return value
        return None

    def all_headers(self, name: str) -> list[str]:
        wanted = name.lower()
        return [value for header_name, value in self.headers if header_name.lower() == wanted]

    def cseq_method(self) -> str:
        return (self.header("CSeq") or " ").split()[-1]

    def cseq_number(self) -> int:
        return int((self.header("CSeq") or "0").split()[0])

    def to_text(self) -> str:
        lines = [self.first_line, *[f"{name}: {value}" for name, value in self.headers]]
        return "\r\n".join(lines) + "\r\n\r\n" + self.body


def parse_message(text: str) -> Message:
    head, _, body = text.partition("\r\n\r\n")
    lines = head.split("\r\n")
    first_line = lines[0]
    headers: list[tuple[str, str]] = []
    for line in lines[1:]:
        if line[:1] in (" ", "\t") and headers:
            name, value = headers[-1]
            headers[-1] = (name, f"{value} {line.strip()}")
            continue
        name, _, value = line.partition(":")
        name = name.strip()
        headers.append((COMPACT_NAMES.get(name.lower(), name), value.strip()))
    return Message(first_line=first_line, headers=headers, body=body)


def tag_of(header_value: str | None) -> str | None:
    if not header_value:
        return None
    for piece in header_value.split(";")[1:]:
        name, _, value = piece.strip().partition("=")
        if name.strip().lower() == "tag":
            return value.strip()
    return None


def uri_between_brackets(header_value: str) -> str:
    start = header_value.find("<")
    end = header_value.find(">", start + 1)
    if start >= 0 and end > start:
        return header_value[start + 1 : end]
    return header_value.split(";")[0].strip()


def new_branch() -> str:
    return f"z9hG4bK{secrets.token_hex(8)}"


def build_sdp(
    local_ip: str, rtp_port: int, codecs: list[str], *, srtp: bool = False, session_id: int = 0
) -> str:
    """An SDP offer or answer. Only the codecs named are listed, in the order given."""
    payloads = [RTP_PAYLOAD_TYPES[codec] for codec in codecs]
    proto = "RTP/SAVP" if srtp else "RTP/AVP"
    lines = [
        "v=0",
        f"o=- {session_id or secrets.randbelow(1_000_000)} 1 IN IP4 {local_ip}",
        "s=arohha-spike",
        f"c=IN IP4 {local_ip}",
        "t=0 0",
        f"m=audio {rtp_port} {proto} {' '.join(map(str, payloads))} 101",
    ]
    for codec, payload in zip(codecs, payloads, strict=True):
        lines.append(f"a=rtpmap:{payload} {codec}/8000")
    lines += ["a=rtpmap:101 telephone-event/8000", "a=fmtp:101 0-15", "a=sendrecv", "a=ptime:20"]
    if srtp:
        key = base64.b64encode(secrets.token_bytes(30)).decode()
        lines.append(f"a=crypto:1 AES_CM_128_HMAC_SHA1_80 inline:{key}")
    return "\r\n".join(lines) + "\r\n"


def parse_sdp(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {
        "proto": None,
        "payloads": [],
        "rtpmap": {},
        "crypto": [],
        "ip": None,
        "port": None,
    }
    for line in text.splitlines():
        if line.startswith("c=IN IP4 "):
            result["ip"] = line.split()[-1]
        elif line.startswith("m=audio "):
            parts = line.split()
            result["port"] = int(parts[1])
            result["proto"] = parts[2]
            result["payloads"] = parts[3:]
        elif line.startswith("a=rtpmap:"):
            payload, _, codec = line[len("a=rtpmap:") :].partition(" ")
            result["rtpmap"][payload] = codec
        elif line.startswith("a=crypto:"):
            result["crypto"].append(line[len("a=crypto:") :].split()[1])
    return result


def chosen_codec(sdp: dict[str, Any]) -> str | None:
    for payload in sdp.get("payloads", []):
        name = sdp["rtpmap"].get(payload)
        if name and not name.lower().startswith("telephone-event"):
            return name.split("/")[0]
    return None


class RtpSink(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.packets = 0
        self.first_packet_at: float | None = None

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.packets += 1
        if self.first_packet_at is None:
            self.first_packet_at = time.time()


@dataclass
class Trace:
    entries: list[dict[str, Any]] = field(default_factory=list)

    def add(self, direction: str, transport: str, peer: str, text: str) -> None:
        self.entries.append(
            {"t": time.time(), "dir": direction, "transport": transport, "peer": peer, "text": text}
        )


class Connection:
    """One logical path to a peer: the shared UDP socket, or a TCP/TLS stream."""

    def __init__(self, ua: Ua, name: str, peer: tuple[str, int]) -> None:
        self.ua = ua
        self.name = name
        self.peer = peer
        self.writer: asyncio.StreamWriter | None = None
        self.reader_task: asyncio.Task[None] | None = None
        self.tls_info: dict[str, Any] = {}

    def send(self, text: str) -> None:
        data = text.encode("utf-8", errors="surrogateescape")
        if self.writer is not None:
            self.writer.write(data)
        else:
            self.ua.udp_send(data, self.peer)

    @classmethod
    async def open_stream(
        cls, ua: Ua, transport: str, peer: tuple[str, int], tls_ca: str | None
    ) -> Connection:
        connection = cls(ua, transport, peer)
        ssl_context: ssl.SSLContext | None = None
        if transport == "tls":
            ssl_context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=tls_ca)
            ssl_context.check_hostname = False
            ssl_context.verify_mode = ssl.CERT_REQUIRED if tls_ca else ssl.CERT_NONE
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(peer[0], peer[1], ssl=ssl_context), timeout=10
        )
        connection.writer = writer
        if ssl_context is not None:
            ssl_object = writer.get_extra_info("ssl_object")
            connection.tls_info = {
                "version": ssl_object.version(),
                "cipher": ssl_object.cipher()[0] if ssl_object.cipher() else None,
                "peer_subject": ssl_object.getpeercert().get("subject") if tls_ca else "not verified",
                "client_certificate_sent": False,
            }
        connection.reader_task = asyncio.create_task(connection._read_loop(reader))
        return connection

    async def _read_loop(self, reader: asyncio.StreamReader) -> None:
        buffer = b""
        try:
            while True:
                chunk = await reader.read(65536)
                if not chunk:
                    return
                buffer += chunk
                while True:
                    end = buffer.find(b"\r\n\r\n")
                    if end < 0:
                        break
                    head = buffer[:end].decode("utf-8", errors="surrogateescape")
                    length = 0
                    for line in head.split("\r\n")[1:]:
                        name, _, value = line.partition(":")
                        if name.strip().lower() in ("content-length", "l"):
                            length = int(value.strip() or "0")
                    total = end + 4 + length
                    if len(buffer) < total:
                        break
                    message = buffer[:total].decode("utf-8", errors="surrogateescape")
                    buffer = buffer[total:]
                    self.ua.on_message(message, self.peer, self)
        except (ConnectionError, OSError):
            return

    def close(self) -> None:
        if self.writer is not None:
            self.writer.close()
        if self.reader_task is not None:
            self.reader_task.cancel()


class UacCall:
    """One call placed by this agent. Follows the INVITE transaction and the dialog."""

    def __init__(self, ua: Ua, params: dict[str, Any], connection: Connection) -> None:
        self.ua = ua
        self.params = params
        self.connection = connection
        self.call_id = f"{uuid.uuid4().hex}@{ua.ip}"
        self.from_tag = secrets.token_hex(6)
        self.branch = new_branch()
        self.transport_token = params["transport"].upper()
        self.inbox: asyncio.Queue[Message] = asyncio.Queue()
        self.trace = Trace()
        self.summary: dict[str, Any] = {
            "call_id": self.call_id,
            "transport": params["transport"],
            "n_180": 0,
            "n_100": 0,
            "first_100_at": None,
            "first_180_at": None,
            "final_status": None,
            "final_reason": None,
            "final_at": None,
            "answer_sdp": None,
            "refer": [],
            "rtp_packets_received": 0,
            "byes_received": 0,
            "tls": connection.tls_info,
        }
        self.remote_tag: str | None = None
        self.remote_target: str | None = None
        self.route_set: list[str] = []
        self.cseq = 1
        self.rtp_sink: RtpSink | None = None
        self.rtp_transport: asyncio.DatagramTransport | None = None
        self.local_rtp_port = params.get("rtp_port", ua.next_rtp_port())
        self.notify_tasks: list[asyncio.Task[None]] = []
        self.dialog_ended = asyncio.Event()

    @property
    def to_uri(self) -> str:
        return f"sip:{self.params['to']}@{self.params['target_host']}"

    def from_header(self) -> str:
        return (
            f'"{self.params.get("from_display", "Caller")}" '
            f"<sip:{self.params['from']}@{self.ua.ip}>;tag={self.from_tag}"
        )

    def to_header(self, with_tag: bool) -> str:
        base = f"<{self.to_uri}>"
        if with_tag and self.remote_tag:
            return f"{base};tag={self.remote_tag}"
        return base

    def contact_header(self) -> str:
        transport_param = (
            "" if self.params["transport"] == "udp" else f";transport={self.params['transport']}"
        )
        return f"<sip:{self.params['from']}@{self.ua.ip}:{self.ua.udp_port}{transport_param}>"

    def via_header(self, branch: str) -> str:
        transport = self.params["transport"].upper()
        return f"SIP/2.0/{transport} {self.ua.ip}:{self.ua.udp_port};branch={branch};rport"

    def build_invite(self) -> Message:
        sdp = build_sdp(
            self.ua.ip,
            self.local_rtp_port,
            self.params.get("codecs", ["PCMA", "PCMU"]),
            srtp=bool(self.params.get("srtp")),
        )
        headers: list[tuple[str, str]] = [
            ("Via", self.via_header(self.branch)),
            ("Max-Forwards", "70"),
            ("From", self.from_header()),
            ("To", self.to_header(False)),
            ("Call-ID", self.call_id),
            ("CSeq", "1 INVITE"),
            ("Contact", self.contact_header()),
            ("User-Agent", "arohha-spike-ua/1.0"),
            ("Allow", "INVITE, ACK, CANCEL, BYE, REFER, NOTIFY, OPTIONS"),
            ("Supported", "replaces, timer"),
        ]
        for name, value in self.params.get("extra_headers", []):
            headers.append((name, value))
        headers += [("Content-Type", "application/sdp"), ("Content-Length", str(len(sdp)))]
        request_uri = f"INVITE {self.to_uri}{self._transport_suffix()} SIP/2.0"
        return Message(first_line=request_uri, headers=headers, body=sdp)

    def _transport_suffix(self) -> str:
        return "" if self.params["transport"] == "udp" else f";transport={self.params['transport']}"

    def send(self, message: Message) -> None:
        text = message.to_text()
        self.connection.send(text)
        peer = f"{self.connection.peer[0]}:{self.connection.peer[1]}"
        self.trace.add("tx", self.params["transport"], peer, text)

    async def run(self) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        self.rtp_sink = RtpSink()
        self.rtp_transport, _ = await loop.create_datagram_endpoint(
            lambda: self.rtp_sink, local_addr=(self.ua.ip, self.local_rtp_port)
        )
        invite = self.build_invite()
        self.summary["invite_sent_at"] = time.time()
        self.send(invite)
        overall_deadline = loop.time() + float(self.params.get("timeout_s", 30))
        cancel_at = (
            loop.time() + float(self.params["cancel_after_s"]) if self.params.get("cancel_after_s") else None
        )
        retransmit_interval = T1_SECONDS
        next_retransmit = loop.time() + retransmit_interval
        retransmits = 0
        canceled = False
        got_response = False
        while True:
            now = loop.time()
            if now >= overall_deadline:
                self.summary["outcome"] = "timeout_waiting_final"
                return await self._finish()
            wait_for = overall_deadline - now
            if not got_response and self.params["transport"] == "udp":
                wait_for = min(wait_for, max(next_retransmit - now, 0.01))
            if cancel_at is not None and not canceled:
                wait_for = min(wait_for, max(cancel_at - now, 0.01))
            try:
                message = await asyncio.wait_for(self.inbox.get(), timeout=wait_for)
            except TimeoutError:
                if not got_response and self.params["transport"] == "udp" and loop.time() >= next_retransmit:
                    retransmits += 1
                    if retransmits > MAX_INVITE_RETRANSMITS:
                        self.summary["outcome"] = "no_response_to_invite"
                        return await self._finish()
                    self.send(invite)
                    retransmit_interval = min(retransmit_interval * 2, 4.0)
                    next_retransmit = loop.time() + retransmit_interval
                if cancel_at is not None and not canceled and loop.time() >= cancel_at:
                    canceled = True
                    self.send(self._build_cancel())
                    self.summary["cancel_sent_at"] = time.time()
                continue
            status = message.status
            got_response = True
            if status is None:
                continue
            if message.cseq_method() != "INVITE":
                continue
            if status == 100:
                self.summary["n_100"] += 1
                self.summary["first_100_at"] = self.summary["first_100_at"] or self._last_rx_time()
                continue
            if status < 200:
                if status == 180:
                    self.summary["n_180"] += 1
                    self.summary["first_180_at"] = self.summary["first_180_at"] or self._last_rx_time()
                    self.summary["sdp_in_180"] = bool(message.body.strip())
                continue
            self.summary["final_status"] = status
            self.summary["final_reason"] = message.reason_phrase
            self.summary["final_at"] = self._last_rx_time()
            self.summary["final_headers"] = {
                name: value for name, value in message.headers if name.lower() in ("reason", "x-reason")
            }
            self.remote_tag = tag_of(message.header("To"))
            if status >= 300:
                self.send(self._build_ack_for_failure())
                self.summary["outcome"] = "rejected"
                return await self._finish()
            self.remote_target = uri_between_brackets(message.header("Contact") or "") or self.to_uri
            self.route_set = list(reversed(message.all_headers("Record-Route")))
            self.summary["answer_sdp"] = parse_sdp(message.body)
            self.summary["codec_selected"] = chosen_codec(self.summary["answer_sdp"])
            self.send(self._build_in_dialog("ACK", cseq=invite.cseq_number()))
            self.summary["ack_sent_at"] = time.time()
            await self._hold(message)
            return await self._finish()

    def _last_rx_time(self) -> float:
        return self.trace.entries[-1]["t"] if self.trace.entries else time.time()

    async def _hold(self, answer: Message) -> None:
        hold_seconds = float(self.params.get("hold_s", 2.0))
        loop = asyncio.get_running_loop()
        deadline = loop.time() + hold_seconds
        rtp_task: asyncio.Task[None] | None = None
        answer_sdp = self.summary["answer_sdp"]
        codec = self.summary.get("codec_selected")
        if (
            self.params.get("send_rtp", True)
            and not self.params.get("srtp")
            and answer_sdp["port"]
            and codec in SILENCE_BYTE
        ):
            rtp_task = asyncio.create_task(
                self._send_rtp(answer_sdp["ip"], answer_sdp["port"], codec, hold_seconds)
            )
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0 or self.dialog_ended.is_set():
                break
            try:
                message = await asyncio.wait_for(self.inbox.get(), timeout=remaining)
            except TimeoutError:
                break
            if message.is_request and message.method == "BYE":
                break
        if rtp_task is not None:
            rtp_task.cancel()
        self.summary["rtp_packets_received"] = self.rtp_sink.packets if self.rtp_sink else 0
        if self.dialog_ended.is_set():
            self.summary["outcome"] = "ended_by_peer"
            return
        if self.params.get("send_bye", True):
            bye = self._build_in_dialog("BYE", cseq=self._next_cseq())
            self.send(bye)
            self.summary["bye_sent_at"] = time.time()
            deadline = loop.time() + 3
            while loop.time() < deadline:
                try:
                    message = await asyncio.wait_for(self.inbox.get(), timeout=deadline - loop.time())
                except TimeoutError:
                    break
                if not message.is_request and message.cseq_method() == "BYE":
                    self.summary["bye_response"] = message.status
                    break
        self.summary["outcome"] = "completed"

    def _next_cseq(self) -> int:
        self.cseq += 1
        return self.cseq

    async def _send_rtp(self, ip: str, port: int, codec: str, duration: float) -> None:
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(asyncio.DatagramProtocol, remote_addr=(ip, port))
        payload_type = RTP_PAYLOAD_TYPES[codec]
        payload = bytes([SILENCE_BYTE[codec]]) * 160
        ssrc = secrets.randbits(32)
        sequence = secrets.randbits(16)
        timestamp = secrets.randbits(32)
        count = int(duration / 0.02) + 1
        try:
            for _ in range(count):
                header = struct.pack(
                    "!BBHII", 0x80, payload_type, sequence & 0xFFFF, timestamp & 0xFFFFFFFF, ssrc
                )
                transport.sendto(header + payload)
                sequence += 1
                timestamp += 160
                await asyncio.sleep(0.02)
        finally:
            transport.close()

    def _build_cancel(self) -> Message:
        return Message(
            first_line=f"CANCEL {self.to_uri}{self._transport_suffix()} SIP/2.0",
            headers=[
                ("Via", self.via_header(self.branch)),
                ("Max-Forwards", "70"),
                ("From", self.from_header()),
                ("To", self.to_header(False)),
                ("Call-ID", self.call_id),
                ("CSeq", "1 CANCEL"),
                ("Content-Length", "0"),
            ],
            body="",
        )

    def _build_ack_for_failure(self) -> Message:
        return Message(
            first_line=f"ACK {self.to_uri}{self._transport_suffix()} SIP/2.0",
            headers=[
                ("Via", self.via_header(self.branch)),
                ("Max-Forwards", "70"),
                ("From", self.from_header()),
                ("To", self.to_header(True)),
                ("Call-ID", self.call_id),
                ("CSeq", "1 ACK"),
                ("Content-Length", "0"),
            ],
            body="",
        )

    def _build_in_dialog(
        self, method: str, cseq: int, body: str = "", extra: list[tuple[str, str]] | None = None
    ) -> Message:
        branch = new_branch()
        target = self.remote_target or self.to_uri
        headers: list[tuple[str, str]] = [
            ("Via", self.via_header(branch)),
            ("Max-Forwards", "70"),
        ]
        headers += [("Route", route) for route in self.route_set]
        headers += [
            ("From", self.from_header()),
            ("To", self.to_header(True)),
            ("Call-ID", self.call_id),
            ("CSeq", f"{cseq} {method}"),
            ("Contact", self.contact_header()),
        ]
        headers += extra or []
        headers += [("Content-Length", str(len(body)))]
        return Message(first_line=f"{method} {target} SIP/2.0", headers=headers, body=body)

    def handle_request(self, message: Message) -> None:
        """A request inside this dialog, sent by the peer."""
        method = message.method
        if method == "BYE":
            self.summary["byes_received"] += 1
            self.send_response(message, 200, "OK")
            self.dialog_ended.set()
            self.inbox.put_nowait(message)
        elif method == "REFER":
            self.summary["refer"].append(
                {
                    "at": time.time(),
                    "refer_to": message.header("Refer-To"),
                    "referred_by": message.header("Referred-By"),
                    "accepted": self.params.get("accept_refer", True),
                }
            )
            if self.params.get("accept_refer", True):
                self.send_response(message, 202, "Accepted")
                self.notify_tasks.append(asyncio.create_task(self._send_refer_notifies()))
            else:
                self.send_response(message, 603, "Declined")
        elif method in ("OPTIONS", "UPDATE", "INFO", "NOTIFY"):
            self.send_response(message, 200, "OK")
        elif method == "ACK":
            pass
        else:
            self.send_response(message, 501, "Not Implemented")

    async def _send_refer_notifies(self) -> None:
        for status_line, state in (
            ("SIP/2.0 100 Trying", "active;expires=60"),
            ("SIP/2.0 200 OK", "terminated;reason=noresource"),
        ):
            await asyncio.sleep(0.1)
            body = f"{status_line}\r\n"
            notify = self._build_in_dialog(
                "NOTIFY",
                cseq=self._next_cseq(),
                body=body,
                extra=[
                    ("Event", "refer"),
                    ("Subscription-State", state),
                    ("Content-Type", "message/sipfrag;version=2.0"),
                ],
            )
            self.send(notify)

    def send_response(
        self,
        request: Message,
        status: int,
        reason: str,
        body: str = "",
        extra: list[tuple[str, str]] | None = None,
    ) -> None:
        headers: list[tuple[str, str]] = [("Via", value) for value in request.all_headers("Via")]
        to_value = request.header("To") or ""
        if "tag=" not in to_value:
            to_value = f"{to_value};tag={self.from_tag}"
        headers += [
            ("From", request.header("From") or ""),
            ("To", to_value),
            ("Call-ID", request.header("Call-ID") or ""),
            ("CSeq", request.header("CSeq") or ""),
            ("Contact", self.contact_header()),
        ]
        headers += extra or []
        headers += [("Content-Length", str(len(body)))]
        message = Message(first_line=f"SIP/2.0 {status} {reason}", headers=headers, body=body)
        self.send(message)

    async def _finish(self) -> dict[str, Any]:
        for task in self.notify_tasks:
            await asyncio.wait([task], timeout=2)
        await asyncio.sleep(0.05)
        self.ua.forget_call(self)
        if self.rtp_transport is not None:
            self.rtp_transport.close()
        self.connection.close()
        return {"summary": self.summary, "trace": self.trace.entries}


class Ua:
    """Everything that shares this agent's addresses: the control port, UDP SIP and answer logic."""

    def __init__(self, ip: str, udp_port: int, control_port: int, tls_ca: str | None) -> None:
        self.ip = ip
        self.udp_port = udp_port
        self.control_port = control_port
        self.tls_ca = tls_ca
        self.calls: dict[str, UacCall] = {}
        self.uas_calls: dict[str, UasCall] = {}
        self.uas_config: dict[str, Any] = {}
        self.uas_log: list[dict[str, Any]] = []
        self.udp_transport: asyncio.DatagramTransport | None = None
        self._rtp_cursor = 21000
        self._background_tasks: set[asyncio.Task[None]] = set()

    def next_rtp_port(self) -> int:
        self._rtp_cursor += 2
        if self._rtp_cursor > 21500:
            self._rtp_cursor = 21000
        return self._rtp_cursor

    def udp_send(self, data: bytes, peer: tuple[str, int]) -> None:
        if self.udp_transport is None:
            raise RuntimeError("UDP transport not started")
        self.udp_transport.sendto(data, peer)

    def forget_call(self, call: UacCall) -> None:
        self.calls.pop(call.call_id, None)

    def on_message(self, text: str, peer: tuple[str, int], connection: Connection | None) -> None:
        try:
            message = parse_message(text)
        except (ValueError, IndexError):
            self.uas_log.append({"t": time.time(), "note": "unparseable", "text": text[:200]})
            return
        call_id = message.header("Call-ID") or ""
        uac = self.calls.get(call_id)
        if uac is not None:
            uac.trace.add("rx", uac.params["transport"], f"{peer[0]}:{peer[1]}", text)
            if message.is_request:
                uac.handle_request(message)
            else:
                uac.inbox.put_nowait(message)
            return
        uas = self.uas_calls.get(call_id)
        if uas is None:
            if not message.is_request:
                self.uas_log.append({"t": time.time(), "note": "response without a call", "text": text[:300]})
                return
            if message.method == "OPTIONS":
                reply = self._simple_response(message, 200, "OK")
                self._reply(reply, peer, connection)
                return
            if message.method != "INVITE":
                self._reply(
                    self._simple_response(message, 481, "Call/Transaction Does Not Exist"), peer, connection
                )
                return
            uas = UasCall(self, message, peer, connection)
            self.uas_calls[call_id] = uas
            task = asyncio.create_task(uas.run())
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)
        uas.on_message(message, text)

    def _simple_response(self, request: Message, status: int, reason: str) -> Message:
        headers: list[tuple[str, str]] = [("Via", value) for value in request.all_headers("Via")]
        to_value = request.header("To") or ""
        if "tag=" not in to_value:
            to_value = f"{to_value};tag={secrets.token_hex(6)}"
        headers += [
            ("From", request.header("From") or ""),
            ("To", to_value),
            ("Call-ID", request.header("Call-ID") or ""),
            ("CSeq", request.header("CSeq") or ""),
            ("Content-Length", "0"),
        ]
        return Message(first_line=f"SIP/2.0 {status} {reason}", headers=headers, body="")

    def _reply(self, message: Message, peer: tuple[str, int], connection: Connection | None) -> None:
        data = message.to_text().encode("utf-8", errors="surrogateescape")
        if connection is not None:
            connection.send(message.to_text())
        else:
            self.udp_send(data, peer)

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self.udp_transport, _ = await loop.create_datagram_endpoint(
            lambda: _UdpProtocol(self),
            local_addr=("0.0.0.0", self.udp_port),  # noqa: S104 - test container only
        )
        server = await asyncio.start_server(self._control_client, "0.0.0.0", self.control_port)  # noqa: S104
        print(f"sip_ua listening: sip udp {self.ip}:{self.udp_port}, control {self.control_port}", flush=True)
        async with server:
            await server.serve_forever()

    async def _control_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                line = await reader.readline()
                if not line:
                    return
                command = json.loads(line)
                reply = await self._handle_command(command)
                writer.write((json.dumps(reply) + "\n").encode())
                await writer.drain()
        except (ConnectionError, OSError):
            return
        finally:
            writer.close()

    async def _handle_command(self, command: dict[str, Any]) -> dict[str, Any]:
        action = command.get("action")
        if action == "ping":
            return {"ok": True, "ip": self.ip}
        if action == "invite":
            return await self._place_call(command)
        if action == "arm_uas":
            self.uas_config = dict(command)
            self.uas_log.clear()
            return {"ok": True}
        if action == "uas_log":
            return {"ok": True, "log": self.uas_log, "active": list(self.uas_calls)}
        return {"ok": False, "error": f"unknown action {action}"}

    async def _place_call(self, params: dict[str, Any]) -> dict[str, Any]:
        host, _, port_text = params["target"].partition(":")
        peer = (host, int(port_text or "5060"))
        params.setdefault("transport", "udp")
        params.setdefault("target_host", host)
        if params["transport"] == "udp":
            connection = Connection(self, "udp", peer)
        else:
            try:
                connection = await Connection.open_stream(self, params["transport"], peer, self.tls_ca)
            except (OSError, ssl.SSLError, TimeoutError) as error:
                return {"ok": False, "error": f"{type(error).__name__}: {error}"}
        call = UacCall(self, params, connection)
        self.calls[call.call_id] = call
        try:
            result = await call.run()
            result["ok"] = True
            return result
        finally:
            self.forget_call(call)


class _UdpProtocol(asyncio.DatagramProtocol):
    def __init__(self, ua: Ua) -> None:
        self.ua = ua

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.ua.on_message(data.decode("utf-8", errors="surrogateescape"), addr, None)


class UasCall:
    """Answers an INVITE sent to this agent (the human leg in E-10)."""

    def __init__(self, ua: Ua, invite: Message, peer: tuple[str, int], connection: Connection | None) -> None:
        self.ua = ua
        self.invite = invite
        self.peer = peer
        self.connection = connection
        self.to_tag = secrets.token_hex(6)
        self.trace = Trace()
        self.events: asyncio.Queue[Message] = asyncio.Queue()
        self.call_id = invite.header("Call-ID") or ""
        self.record: dict[str, Any] = {
            "call_id": self.call_id,
            "received_at": time.time(),
            "request_line": invite.first_line,
            "from": invite.header("From"),
            "to": invite.header("To"),
            "headers": invite.headers,
            "offer_sdp": parse_sdp(invite.body),
        }

    def on_message(self, message: Message, raw: str) -> None:
        self.trace.add("rx", "udp", f"{self.peer[0]}:{self.peer[1]}", raw)
        self.events.put_nowait(message)

    def _send(self, message: Message) -> None:
        self.ua._reply(message, self.peer, self.connection)
        self.trace.add("tx", "udp", f"{self.peer[0]}:{self.peer[1]}", message.to_text())

    def _response(
        self, request: Message, status: int, reason: str, body: str = "", content_type: str | None = None
    ) -> Message:
        headers: list[tuple[str, str]] = [("Via", value) for value in request.all_headers("Via")]
        to_value = request.header("To") or ""
        if "tag=" not in to_value:
            to_value = f"{to_value};tag={self.to_tag}"
        headers += [
            ("From", request.header("From") or ""),
            ("To", to_value),
            ("Call-ID", self.call_id),
            ("CSeq", request.header("CSeq") or ""),
            ("Contact", f"<sip:human@{self.ua.ip}:{self.ua.udp_port}>"),
        ]
        if content_type:
            headers.append(("Content-Type", content_type))
        headers.append(("Content-Length", str(len(body))))
        return Message(first_line=f"SIP/2.0 {status} {reason}", headers=headers, body=body)

    async def run(self) -> None:
        config = self.ua.uas_config
        try:
            self._send(self._response(self.invite, 100, "Trying"))
            self._send(self._response(self.invite, 180, "Ringing"))
            await asyncio.sleep(float(config.get("answer_after_s", 0.2)))
            status = int(config.get("answer_status", 200))
            if status != 200:
                self._send(self._response(self.invite, status, config.get("answer_reason", "Busy Here")))
                self.record["outcome"] = f"replied_{status}"
                return
            offer = parse_sdp(self.invite.body)
            codec = next(
                (
                    name
                    for payload in offer["payloads"]
                    if (name := (offer["rtpmap"].get(payload) or "").split("/")[0]) in SILENCE_BYTE
                ),
                "PCMA",
            )
            sdp = build_sdp(self.ua.ip, self.ua.next_rtp_port(), [codec])
            self._send(self._response(self.invite, 200, "OK", body=sdp, content_type="application/sdp"))
            self.record["answered_at"] = time.time()
            self.record["outcome"] = "answered"
            deadline = time.monotonic() + float(config.get("hold_s", 10))
            while time.monotonic() < deadline:
                try:
                    message = await asyncio.wait_for(self.events.get(), timeout=deadline - time.monotonic())
                except TimeoutError:
                    break
                if message.is_request:
                    if message.method == "ACK":
                        self.record["ack_received_at"] = time.time()
                    elif message.method == "BYE":
                        self._send(self._response(message, 200, "OK"))
                        self.record["bye_received_at"] = time.time()
                        break
                    elif message.method in ("OPTIONS", "UPDATE", "INFO"):
                        self._send(self._response(message, 200, "OK"))
        finally:
            self.record["trace"] = self.trace.entries
            self.ua.uas_log.append(self.record)
            self.ua.uas_calls.pop(self.call_id, None)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ip", required=True, help="address other parties should use to reach this agent")
    parser.add_argument("--udp-port", type=int, default=5062)
    parser.add_argument("--control-port", type=int, default=6000)
    parser.add_argument("--tls-ca", default=None, help="CA file to verify the server certificate")
    args = parser.parse_args()
    asyncio.run(Ua(args.ip, args.udp_port, args.control_port, args.tls_ca).start())


if __name__ == "__main__":
    main()
