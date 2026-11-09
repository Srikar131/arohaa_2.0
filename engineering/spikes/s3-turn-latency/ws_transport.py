"""A small seam between the vendor WebSocket clients and the WebSocket library.

The clients speak this protocol, so their logic is tested with in-memory fakes and only `AiohttpConnector`
touches the network. No message or exception produced here contains a request header, because the API keys
travel in headers.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Protocol

KIND_TEXT: Final = "text"
KIND_BINARY: Final = "binary"
KIND_CLOSED: Final = "closed"

_MAX_MESSAGE_BYTES: Final = 16 * 1024 * 1024


@dataclass(frozen=True)
class WsMessage:
    """One received message. `close_code` is set for `KIND_CLOSED`, or None when the code is unknown."""

    kind: str
    data: str | bytes | None = None
    close_code: int | None = None


class WsConnection(Protocol):
    async def send_text(self, text: str) -> None: ...

    async def receive(self) -> WsMessage: ...

    async def close(self) -> None: ...


class WsConnector(Protocol):
    async def __call__(self, url: str, headers: Mapping[str, str]) -> WsConnection: ...


class WsHandshakeError(RuntimeError):
    """The server refused the WebSocket upgrade. `status` is the HTTP status when one was returned."""

    def __init__(self, status: int | None, reason: str) -> None:
        super().__init__(f"WebSocket handshake failed (status {status}): {reason}")
        self.status = status
        self.reason = reason


class AiohttpConnector:
    """Opens WebSockets with aiohttp: no compression, and aiohttp answers server pings by itself."""

    def __init__(self, session: Any) -> None:
        self._session = session

    async def __call__(self, url: str, headers: Mapping[str, str]) -> WsConnection:
        import aiohttp

        try:
            websocket = await self._session.ws_connect(
                url,
                headers=dict(headers),
                compress=0,
                heartbeat=None,
                autoping=True,
                max_msg_size=_MAX_MESSAGE_BYTES,
            )
        except aiohttp.WSServerHandshakeError as exc:
            # Only the status and reason phrase: the exception object also holds the request headers.
            raise WsHandshakeError(exc.status, exc.message) from None
        except aiohttp.ClientError as exc:
            raise WsHandshakeError(None, type(exc).__name__) from None
        return _AiohttpConnection(websocket)


class _AiohttpConnection:
    """Adapts an aiohttp client WebSocket to `WsConnection`."""

    def __init__(self, websocket: Any) -> None:
        self._websocket = websocket

    async def send_text(self, text: str) -> None:
        await self._websocket.send_str(text)

    async def receive(self) -> WsMessage:
        import aiohttp

        message = await self._websocket.receive()
        if message.type == aiohttp.WSMsgType.TEXT:
            return WsMessage(KIND_TEXT, data=message.data)
        if message.type == aiohttp.WSMsgType.BINARY:
            return WsMessage(KIND_BINARY, data=message.data)
        return WsMessage(KIND_CLOSED, close_code=self._websocket.close_code)

    async def close(self) -> None:
        await self._websocket.close()
