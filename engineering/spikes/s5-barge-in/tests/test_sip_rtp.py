"""The SIP user agent against an in-process stand-in for the SIP service, on the loopback address."""

from __future__ import annotations

import asyncio

import pytest
from g711 import ulaw_to_pcm
from sip_rtp import (
    PAYLOAD_TYPE_PCMU,
    SipCall,
    SipCallConfig,
    SipError,
    build_offer,
    build_rtp,
    parse_sdp,
    parse_sip_message,
)


class FakeSipServer(asyncio.DatagramProtocol):
    """Answers an INVITE like the LiveKit SIP service would: 100, 180, then 200 OK with SDP; BYE gets 200."""

    def __init__(
        self, *, media_port: int, media_host: str = "172.31.250.21", final_status: int = 200
    ) -> None:
        self.media_port = media_port
        self.media_host = media_host
        self.final_status = final_status
        self.transport: asyncio.DatagramTransport | None = None
        self.invite_count = 0
        self.received_methods: list[str] = []
        self.got_ack = asyncio.Event()
        self.got_bye = asyncio.Event()
        self.offer: str | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        text = data.decode("utf-8")
        head, _, body = text.partition("\r\n\r\n")
        lines = head.split("\r\n")
        method = lines[0].split(" ", 1)[0]
        self.received_methods.append(method)
        if method == "INVITE":
            self.invite_count += 1
            self.offer = body
            self._respond(lines, addr, "100 Trying", "")
            self._respond(lines, addr, "180 Ringing", "")
            if self.final_status == 200:
                sdp = (
                    "v=0\r\no=lk 0 0 IN IP4 172.31.250.21\r\ns=-\r\n"
                    f"c=IN IP4 {self.media_host}\r\nt=0 0\r\nm=audio {self.media_port} RTP/AVP 0\r\na=rtpmap:0 PCMU/8000\r\n"
                )
                self._respond(lines, addr, "200 OK", sdp, to_tag="srv1")
            else:
                self._respond(lines, addr, f"{self.final_status} Refused", "", to_tag="srv1")
        elif method == "ACK":
            self.got_ack.set()
        elif method == "BYE":
            self._respond(lines, addr, "200 OK", "", to_tag="srv1")
            self.got_bye.set()

    def _respond(
        self,
        request_lines: list[str],
        addr: tuple[str, int],
        status: str,
        body: str,
        to_tag: str | None = None,
    ) -> None:
        copied = [
            line
            for line in request_lines[1:]
            if line.lower().startswith(("via:", "from:", "call-id:", "cseq:"))
        ]
        to_line = next(line for line in request_lines[1:] if line.lower().startswith("to:"))
        if to_tag and ";tag=" not in to_line:
            to_line += f";tag={to_tag}"
        message = "\r\n".join(
            [f"SIP/2.0 {status}", *copied, to_line, f"Content-Length: {len(body.encode('utf-8'))}", "", body]
        )
        assert self.transport is not None
        self.transport.sendto(message.encode("utf-8"), addr)


async def start_server(**kwargs) -> tuple[asyncio.DatagramTransport, FakeSipServer, int]:
    loop = asyncio.get_running_loop()
    transport, protocol = await loop.create_datagram_endpoint(
        lambda: FakeSipServer(**kwargs), local_addr=("127.0.0.1", 0)
    )
    return transport, protocol, transport.get_extra_info("sockname")[1]


def make_config(port: int, **overrides) -> SipCallConfig:
    config = SipCallConfig(sip_host="127.0.0.1", to_user="+15550001", sip_port=port, invite_timeout_s=5.0)
    for name, value in overrides.items():
        setattr(config, name, value)
    return config


def test_offer_and_sdp_parsing() -> None:
    offer = build_offer("192.168.65.254", 20000)
    media = parse_sdp(offer)
    assert media is not None
    assert (media.address, media.port) == ("192.168.65.254", 20000)
    assert f"m=audio 20000 RTP/AVP {PAYLOAD_TYPE_PCMU}" in offer
    assert "a=rtpmap:0 PCMU/8000" in offer
    assert "a=ptime:20" in offer


def test_sdp_without_media_is_rejected() -> None:
    assert parse_sdp("v=0\r\ns=-\r\n") is None


def test_parse_sip_response() -> None:
    message = b"SIP/2.0 180 Ringing\r\nCall-ID: abc\r\nContent-Length: 0\r\n\r\n"
    response = parse_sip_message(message)
    assert response is not None
    assert response.status == 180
    assert response.reason == "Ringing"
    assert response.headers["call-id"] == "abc"


def test_requests_are_not_parsed_as_responses() -> None:
    assert parse_sip_message(b"BYE sip:a@b SIP/2.0\r\n\r\n") is None


def test_call_setup_receives_media_and_hangs_up() -> None:
    async def scenario() -> None:
        loop = asyncio.get_running_loop()
        transport, server, sip_port = await start_server(media_port=30000)
        call = SipCall(make_config(sip_port, media_target_host="127.0.0.1"))
        try:
            await call.connect()
            await asyncio.wait_for(server.got_ack.wait(), 2.0)
            assert call.answered
            assert call.remote_media is not None
            assert call.remote_media.port == 30000
            assert call.times.ringing_at is not None
            assert call.times.answered_at is not None
            assert server.offer is not None
            assert f"m=audio {call.local_rtp_port}" in server.offer

            # The fake server sends RTP to the port in the offer.
            target = ("127.0.0.1", call.local_rtp_port)
            for sequence in range(3):
                server.transport.sendto(build_rtp(sequence, sequence * 160, 42, b"\xff" * 160), target)
            for _ in range(200):
                if len(call.captured_packets) == 3:
                    break
                await asyncio.sleep(0.005)
            assert [packet.sequence for packet in call.captured_packets] == [0, 1, 2]
            assert ulaw_to_pcm(call.captured_packets[0].payload)[:4] != b""
        finally:
            await call.hang_up()
            await asyncio.wait_for(server.got_bye.wait(), 2.0)
            transport.close()
        assert loop.is_running()

    asyncio.run(scenario())


def test_outgoing_rtp_goes_to_the_redirected_target() -> None:
    async def scenario() -> None:
        loop = asyncio.get_running_loop()
        received: list[bytes] = []

        class Receiver(asyncio.DatagramProtocol):
            def datagram_received(self, data: bytes, addr) -> None:
                received.append(data)

        media_transport, _ = await loop.create_datagram_endpoint(Receiver, local_addr=("127.0.0.1", 0))
        media_port = media_transport.get_extra_info("sockname")[1]
        transport, _server, sip_port = await start_server(media_port=media_port)
        call = SipCall(make_config(sip_port))
        try:
            await call.connect()
            await call.stream_pcm(bytes(320))
            await call.stream_silence(0.02)
            for _ in range(200):
                if len(received) >= 2:
                    break
                await asyncio.sleep(0.005)
            assert len(received) >= 2
            assert received[0][1] == 0  # payload type PCMU in the second byte of the RTP header
            assert len(received[0]) == 12 + 160
        finally:
            await call.hang_up()
            transport.close()
            media_transport.close()

    asyncio.run(scenario())


def test_a_refused_call_raises() -> None:
    async def scenario() -> None:
        transport, _server, sip_port = await start_server(media_port=30000, final_status=486)
        call = SipCall(make_config(sip_port))
        try:
            with pytest.raises(SipError, match="486"):
                await call.connect()
        finally:
            call.close_sockets()
            transport.close()

    asyncio.run(scenario())


def test_silence_from_the_server_times_out() -> None:
    async def scenario() -> None:
        loop = asyncio.get_running_loop()

        class Silent(asyncio.DatagramProtocol):
            pass

        transport, _ = await loop.create_datagram_endpoint(Silent, local_addr=("127.0.0.1", 0))
        port = transport.get_extra_info("sockname")[1]
        call = SipCall(make_config(port, invite_timeout_s=0.3))
        try:
            with pytest.raises(SipError, match="timeout"):
                await call.connect()
        finally:
            call.close_sockets()
            transport.close()

    asyncio.run(scenario())
