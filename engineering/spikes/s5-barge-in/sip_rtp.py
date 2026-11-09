"""A minimal SIP user agent with RTP send and capture, for local experiments against the LiveKit SIP service.

This talks to the local Docker stack only. It places no real call: the only peer is `livekit/sip` on the
loopback address (or a test double in the unit tests). It speaks just enough SIP over UDP to set up one call:
INVITE, 100/180 provisional responses, 200 OK, ACK and BYE, offering PCMU at 8 kHz with 20 ms frames.

Addresses. Inside Docker the SIP service answers with an address the host cannot reach and sends RTP to the
address in our offer, which the container reaches through Docker's host gateway. So the offer can advertise a
separate media address, and outgoing RTP can be redirected to a published host port regardless of what the
answer says.

Captured packets go into `RtpPacket` records with an arrival time from `perf_counter`, the same clock as the
rest of the experiment, so RTP-level timing can be compared directly with events in the worker.
"""

from __future__ import annotations

import asyncio
import contextlib
import random
import struct
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from time import perf_counter
from typing import Final

from g711 import pcm_to_ulaw, ulaw_silence
from rtp_analysis import RtpPacket

RTP_HEADER: Final = struct.Struct("!BBHII")
_RTP_VERSION: Final = 2
PAYLOAD_TYPE_PCMU: Final = 0
SIP_T1_S: Final = 0.5
_SIP_TIMER_F_S: Final = 16.0
_ULAW_SAMPLES_PER_FRAME: Final = 160


class SipError(RuntimeError):
    """A SIP transaction failed."""


def parse_rtp(data: bytes, arrival: float) -> RtpPacket | None:
    """Parse an RTP packet. Anything that is not valid RTP version 2 is ignored."""
    if len(data) < RTP_HEADER.size:
        return None
    first, second, sequence, timestamp, ssrc = RTP_HEADER.unpack(data[: RTP_HEADER.size])
    if first >> 6 != _RTP_VERSION:
        return None
    payload_type = second & 0x7F
    offset = RTP_HEADER.size + (first & 0x0F) * 4
    if first & 0x10:  # header extension
        if len(data) < offset + 4:
            return None
        extension_words = struct.unpack("!H", data[offset + 2 : offset + 4])[0]
        offset += 4 + extension_words * 4
    if offset > len(data):
        return None
    payload = data[offset:]
    if first & 0x20 and payload:  # padding
        payload = payload[: -payload[-1]]
    return RtpPacket(arrival, sequence, timestamp, ssrc, payload_type, payload)


def build_rtp(
    sequence: int, timestamp: int, ssrc: int, payload: bytes, payload_type: int = PAYLOAD_TYPE_PCMU
) -> bytes:
    """One RTP version 2 packet with no extensions."""
    header = RTP_HEADER.pack(
        _RTP_VERSION << 6, payload_type & 0x7F, sequence & 0xFFFF, timestamp & 0xFFFFFFFF, ssrc
    )
    return header + payload


@dataclass
class SipResponse:
    """A parsed SIP response."""

    status: int
    reason: str
    headers: dict[str, str]
    body: str


def parse_sip_message(data: bytes) -> SipResponse | None:
    """Parse a SIP response. Requests from the server are returned as None and handled separately."""
    try:
        text = data.decode("utf-8", errors="replace")
    except Exception:
        return None
    head, _, body = text.partition("\r\n\r\n")
    lines = head.split("\r\n")
    if not lines or not lines[0].startswith("SIP/2.0"):
        return None
    parts = lines[0].split(" ", 2)
    if len(parts) < 2 or not parts[1].isdigit():
        return None
    headers: dict[str, str] = {}
    for line in lines[1:]:
        name, separator, value = line.partition(":")
        if separator:
            headers[name.strip().lower()] = value.strip()
    return SipResponse(int(parts[1]), parts[2] if len(parts) > 2 else "", headers, body)


@dataclass(frozen=True)
class SdpMedia:
    """The media endpoint named in an SDP body."""

    address: str
    port: int


def parse_sdp(body: str) -> SdpMedia | None:
    """Read the connection address and audio port from SDP. Returns None if either is missing."""
    address: str | None = None
    port: int | None = None
    for line in body.splitlines():
        line = line.strip()
        if line.startswith("c=IN IP4 "):
            address = line.split()[2]
        elif line.startswith("m=audio "):
            parts = line.split()
            if len(parts) > 1 and parts[1].isdigit():
                port = int(parts[1])
    if address is None or port is None:
        return None
    return SdpMedia(address, port)


def build_offer(media_ip: str, rtp_port: int, ptime_ms: int = 20) -> str:
    """An SDP offer for PCMU at 8 kHz."""
    return (
        "v=0\r\n"
        f"o=arohha-harness 0 0 IN IP4 {media_ip}\r\n"
        "s=arohha-s5-harness\r\n"
        f"c=IN IP4 {media_ip}\r\n"
        "t=0 0\r\n"
        f"m=audio {rtp_port} RTP/AVP {PAYLOAD_TYPE_PCMU}\r\n"
        f"a=rtpmap:{PAYLOAD_TYPE_PCMU} PCMU/8000\r\n"
        f"a=ptime:{ptime_ms}\r\n"
        "a=sendrecv\r\n"
    )


@dataclass
class SipCallConfig:
    """Where and how to place the call. All addresses are local (FR-10)."""

    sip_host: str
    to_user: str
    from_user: str = "harness"
    sip_port: int = 5060
    local_ip: str = "127.0.0.1"
    local_sip_port: int = 0
    #: The address written into the SDP offer, for the SIP service to send its RTP to.
    media_advertise_ip: str = "127.0.0.1"
    rtp_port: int = 0
    #: Send RTP here regardless of the answer's address (the host's published port on the loopback address).
    media_target_host: str | None = "127.0.0.1"
    invite_timeout_s: float = 15.0


@dataclass
class SipCallTimes:
    """When the setup steps happened, on the capture clock."""

    invite_sent_at: float = 0.0
    ringing_at: float | None = None
    answered_at: float | None = None


class _UdpEndpoint(asyncio.DatagramProtocol):
    """A UDP socket: datagrams are handed to a callback with their arrival time."""

    def __init__(
        self, on_datagram: Callable[[bytes, tuple[str, int], float], None], clock: Callable[[], float]
    ) -> None:
        self._on_datagram = on_datagram
        self._clock = clock
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self._on_datagram(data, addr, self._clock())

    def error_received(self, exc: Exception) -> None:
        """ICMP errors on UDP are expected while the far end is starting up."""


@dataclass
class _Rtp:
    target: tuple[str, int] | None = None
    sequence: int = 0
    timestamp: int = 0
    ssrc: int = field(default_factory=lambda: random.getrandbits(32))
    packets: list[RtpPacket] = field(default_factory=list)


class SipCall:
    """One outbound call to the local SIP service, with RTP in both directions."""

    def __init__(self, config: SipCallConfig, *, clock: Callable[[], float] = perf_counter) -> None:
        self.config = config
        self._clock = clock
        self._sip_endpoint: _UdpEndpoint | None = None
        self._rtp_endpoint: _UdpEndpoint | None = None
        self._responses: asyncio.Queue[SipResponse] = asyncio.Queue()
        self._rtp = _Rtp()
        self._call_id = f"{uuid.uuid4().hex}@arohha-harness"
        self._from_tag = uuid.uuid4().hex[:12]
        self._to_tag: str | None = None
        self._branch = "z9hG4bK" + uuid.uuid4().hex[:16]
        self._cseq = 1
        self._server_addr: tuple[str, int] = (config.sip_host, config.sip_port)
        self.times = SipCallTimes()
        self.remote_media: SdpMedia | None = None
        self.answered = False

    @property
    def captured_packets(self) -> list[RtpPacket]:
        return self._rtp.packets

    @property
    def local_rtp_port(self) -> int:
        assert self._rtp_endpoint is not None
        assert self._rtp_endpoint.transport is not None
        return int(self._rtp_endpoint.transport.get_extra_info("sockname")[1])

    @property
    def local_sip_port(self) -> int:
        assert self._sip_endpoint is not None
        assert self._sip_endpoint.transport is not None
        return int(self._sip_endpoint.transport.get_extra_info("sockname")[1])

    async def open_sockets(self) -> None:
        """Bind the SIP and RTP sockets. Port 0 lets the operating system choose free ports."""
        loop = asyncio.get_running_loop()
        self._sip_endpoint = _UdpEndpoint(self._on_sip_datagram, self._clock)
        # All interfaces, because the SIP container reaches this host through Docker's gateway address.
        await loop.create_datagram_endpoint(
            lambda: self._sip_endpoint,
            local_addr=("0.0.0.0", self.config.local_sip_port),  # noqa: S104
        )
        self._rtp_endpoint = _UdpEndpoint(self._on_rtp_datagram, self._clock)
        await loop.create_datagram_endpoint(
            lambda: self._rtp_endpoint,
            local_addr=("0.0.0.0", self.config.rtp_port),  # noqa: S104
        )

    def _on_sip_datagram(self, data: bytes, addr: tuple[str, int], arrival: float) -> None:
        response = parse_sip_message(data)
        if response is not None:
            self._responses.put_nowait(response)
            return
        # A request from the server (BYE, re-INVITE): answer 200 so the server stops retransmitting.
        self._answer_request_ok(data, addr)

    def _on_rtp_datagram(self, data: bytes, addr: tuple[str, int], arrival: float) -> None:
        packet = parse_rtp(data, arrival)
        if packet is not None:
            self._rtp.packets.append(packet)

    def _answer_request_ok(self, data: bytes, addr: tuple[str, int]) -> None:
        text = data.decode("utf-8", errors="replace")
        head, _, _ = text.partition("\r\n\r\n")
        lines = head.split("\r\n")
        if not lines or lines[0].startswith("SIP/2.0"):
            return
        method = lines[0].split(" ", 1)[0]
        copied = [
            line
            for line in lines[1:]
            if line.lower().startswith(("via:", "from:", "to:", "call-id:", "cseq:"))
        ]
        message = "SIP/2.0 200 OK\r\n" + "\r\n".join(copied) + "\r\nContent-Length: 0\r\n\r\n"
        if self._sip_endpoint is not None and self._sip_endpoint.transport is not None:
            self._sip_endpoint.transport.sendto(message.encode("utf-8"), addr)
        if method == "BYE":
            self.answered = False

    # ---- signalling ----------------------------------------------------------------------------

    def _via(self) -> str:
        return f"SIP/2.0/UDP {self.config.local_ip}:{self.local_sip_port};rport;branch={self._branch}"

    def _from_header(self) -> str:
        return f"<sip:{self.config.from_user}@{self.config.local_ip}>;tag={self._from_tag}"

    def _to_header(self) -> str:
        tag = f";tag={self._to_tag}" if self._to_tag else ""
        return f"<sip:{self.config.to_user}@{self.config.sip_host}>{tag}"

    def _build_invite(self, offer: str) -> bytes:
        lines = [
            f"INVITE sip:{self.config.to_user}@{self.config.sip_host}:{self.config.sip_port} SIP/2.0",
            f"Via: {self._via()}",
            "Max-Forwards: 70",
            f"From: {self._from_header()}",
            f"To: {self._to_header()}",
            f"Call-ID: {self._call_id}",
            f"CSeq: {self._cseq} INVITE",
            f"Contact: <sip:{self.config.from_user}@{self.config.local_ip}:{self.local_sip_port}>",
            "Content-Type: application/sdp",
            f"Content-Length: {len(offer.encode('utf-8'))}",
            "",
            offer,
        ]
        return "\r\n".join(lines).encode("utf-8")

    def _fresh_via(self) -> str:
        """A Via header with a new branch, for a request that starts a new transaction."""
        branch = "z9hG4bK" + uuid.uuid4().hex[:16]
        return f"SIP/2.0/UDP {self.config.local_ip}:{self.local_sip_port};rport;branch={branch}"

    def _build_ack(self) -> bytes:
        lines = [
            f"ACK sip:{self.config.to_user}@{self.config.sip_host}:{self.config.sip_port} SIP/2.0",
            f"Via: {self._fresh_via()}",
            "Max-Forwards: 70",
            f"From: {self._from_header()}",
            f"To: {self._to_header()}",
            f"Call-ID: {self._call_id}",
            f"CSeq: {self._cseq} ACK",
            "Content-Length: 0",
            "",
            "",
        ]
        return "\r\n".join(lines).encode("utf-8")

    def _build_bye(self) -> bytes:
        self._cseq += 1
        lines = [
            f"BYE sip:{self.config.to_user}@{self.config.sip_host}:{self.config.sip_port} SIP/2.0",
            f"Via: {self._fresh_via()}",
            "Max-Forwards: 70",
            f"From: {self._from_header()}",
            f"To: {self._to_header()}",
            f"Call-ID: {self._call_id}",
            f"CSeq: {self._cseq} BYE",
            "Content-Length: 0",
            "",
            "",
        ]
        return "\r\n".join(lines).encode("utf-8")

    def _send_sip(self, message: bytes) -> None:
        assert self._sip_endpoint is not None
        assert self._sip_endpoint.transport is not None
        self._sip_endpoint.transport.sendto(message, self._server_addr)

    async def _next_response(self, timeout_s: float) -> SipResponse:
        try:
            return await asyncio.wait_for(self._responses.get(), timeout_s)
        except TimeoutError:
            raise SipError(f"no SIP response within {timeout_s} s") from None

    async def connect(self) -> None:
        """Place the call: INVITE, wait for 200 OK (retransmitting while silent), then ACK and start media."""
        await self.open_sockets()
        offer = build_offer(self.config.media_advertise_ip, self.local_rtp_port)
        invite = self._build_invite(offer)
        self.times.invite_sent_at = self._clock()
        self._send_sip(invite)
        deadline = self._clock() + self.config.invite_timeout_s
        retransmit_after = SIP_T1_S
        got_provisional = False
        while True:
            remaining = deadline - self._clock()
            if remaining <= 0:
                raise SipError("no final SIP response before the INVITE timeout")
            try:
                response = await self._next_response(min(remaining, retransmit_after))
            except SipError:
                if not got_provisional:
                    self._send_sip(invite)
                    retransmit_after = min(retransmit_after * 2, 4.0)
                continue
            if response.status < 200:
                got_provisional = True
                if response.status in (180, 183) and self.times.ringing_at is None:
                    self.times.ringing_at = self._clock()
                continue
            if response.status >= 300:
                raise SipError(f"call refused: {response.status} {response.reason}")
            break
        to_header = response.headers.get("to", "")
        if ";tag=" in to_header:
            self._to_tag = to_header.split(";tag=", 1)[1].split(";", 1)[0]
        media = parse_sdp(response.body)
        if media is None:
            raise SipError("the 200 OK had no usable SDP")
        self.remote_media = media
        target_host = self.config.media_target_host or media.address
        self._rtp.target = (target_host, media.port)
        self._send_sip(self._build_ack())
        self.times.answered_at = self._clock()
        self.answered = True

    async def hang_up(self, timeout_s: float = 2.0) -> None:
        """Send BYE and wait briefly for the answer, then close the sockets."""
        if self._sip_endpoint is not None and self.answered:
            self._send_sip(self._build_bye())
            with contextlib.suppress(SipError):
                await self._next_response(timeout_s)
        self.answered = False
        self.close_sockets()

    def close_sockets(self) -> None:
        for endpoint in (self._sip_endpoint, self._rtp_endpoint):
            if endpoint is not None and endpoint.transport is not None:
                endpoint.transport.close()

    # ---- media ----------------------------------------------------------------------------------

    def send_payload(self, payload: bytes) -> None:
        """Send one RTP packet carrying `payload`, which is PCMU at 8 kHz."""
        assert self._rtp.target is not None, "the call has no media target yet"
        assert self._rtp_endpoint is not None
        assert self._rtp_endpoint.transport is not None
        packet = build_rtp(self._rtp.sequence, self._rtp.timestamp, self._rtp.ssrc, payload)
        self._rtp.sequence += 1
        self._rtp.timestamp += len(payload)
        self._rtp_endpoint.transport.sendto(packet, self._rtp.target)

    def _skip_packet(self, payload_length: int) -> None:
        """Advance the RTP counters as if a packet had been sent, which is what a lost packet looks like."""
        self._rtp.sequence += 1
        self._rtp.timestamp += payload_length

    async def stream_pcm(
        self,
        pcm: bytes,
        *,
        frame_ms: int = 20,
        jitter_ms: float = 0.0,
        loss_rate: float = 0.0,
        seed: int = 0,
    ) -> None:
        """Send 16-bit 8 kHz PCM in real time, one 20 ms packet at a time, on absolute deadlines.

        `jitter_ms` delays each packet by up to that much past its own slot, and `loss_rate` drops that
        fraction of packets, to simulate a poor network for E-08. The delay is measured from the packet's slot
        and not from the previous send, so it does not build up over the stream. Packets stay in order:
        reordering is not simulated. The same seed gives the same impairment pattern.
        """
        frame_bytes = _ULAW_SAMPLES_PER_FRAME * 2
        impairment = random.Random(seed)  # noqa: S311 (a repeatable test pattern, not security)
        started = self._clock()
        offsets = range(0, len(pcm), frame_bytes)
        for slot, index in enumerate(offsets):
            frame = pcm[index : index + frame_bytes]
            if len(frame) < frame_bytes:
                frame = frame + bytes(frame_bytes - len(frame))
            late_by_s = impairment.uniform(0.0, jitter_ms) / 1000.0 if jitter_ms > 0.0 else 0.0
            await self._sleep_until(started + slot * frame_ms / 1000.0 + late_by_s)
            if loss_rate > 0.0 and impairment.random() < loss_rate:
                self._skip_packet(_ULAW_SAMPLES_PER_FRAME)
            else:
                self.send_payload(pcm_to_ulaw(frame))
        await self._sleep_until(started + len(offsets) * frame_ms / 1000.0)

    async def _sleep_until(self, deadline: float) -> None:
        delay = deadline - self._clock()
        if delay > 0:
            await asyncio.sleep(delay)

    async def stream_silence(self, seconds: float, *, frame_ms: int = 20) -> None:
        """Send silence in real time, so the SIP service keeps receiving a media stream."""
        frames = round(seconds * 1000.0 / frame_ms)
        started = self._clock()
        silence = ulaw_silence(_ULAW_SAMPLES_PER_FRAME)
        for index in range(frames):
            self.send_payload(silence)
            deadline = started + (index + 1) * frame_ms / 1000.0
            delay = deadline - self._clock()
            if delay > 0:
                await asyncio.sleep(delay)


__all__ = [
    "RTP_HEADER",
    "SIP_T1_S",
    "SipCall",
    "SipCallConfig",
    "SipError",
    "build_offer",
    "build_rtp",
    "parse_rtp",
    "parse_sdp",
    "parse_sip_message",
]
