"""A test call from a web browser, for use until the phone number is live (Milestone 1 risks).

``GET /call`` serves one page. Its button asks ``POST /call/start`` for a room and a token; the
worker joins the same room and the browser connects to LiveKit with its microphone.

The routes exist only when BROWSER_CALL_ENABLED is true. They carry no login, so the worker's
port must stay on the loopback interface and be reached through an SSH tunnel. Every call spends
Sarvam and Gemini money, so only a few can run at once.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import timedelta
from typing import Final

from aiohttp import web
from call_session import AGENT_IDENTITY, CallSession, CallSettings
from livekit import api as livekit_api
from settings import Settings
from tenant_facts import TenantFactsError, load_tenant_facts

from arohha_contracts.provider_gate import ResolvedProviders

logger = logging.getLogger("browser-call")

LIVEKIT_CLIENT_SCRIPT: Final = (
    "https://cdn.jsdelivr.net/npm/livekit-client@2.23.0/dist/livekit-client.umd.min.js"
)
_TOKEN_MARGIN: Final = timedelta(minutes=5)


class BrowserCalls:
    """Starts browser calls and keeps count of the ones in progress."""

    def __init__(self, settings: Settings, providers: ResolvedProviders) -> None:
        self._settings = settings
        self._providers = providers
        self._calls: set[asyncio.Task[None]] = set()

    def _token(self, room: str, identity: str, name: str) -> str:
        settings = self._settings
        grants = livekit_api.VideoGrants(room_join=True, room=room, can_publish=True, can_subscribe=True)
        return (
            livekit_api.AccessToken(
                settings.livekit_api_key.get_secret_value(), settings.livekit_api_secret.get_secret_value()
            )
            .with_identity(identity)
            .with_name(name)
            .with_grants(grants)
            .with_ttl(timedelta(seconds=settings.max_call_seconds) + _TOKEN_MARGIN)
            .to_jwt()
        )

    async def _run(self, session: CallSession, room: str) -> None:
        try:
            await session.run()
        except Exception:
            logger.exception("call in room %s failed", room)

    async def start(self, _: web.Request) -> web.Response:
        settings = self._settings
        if len(self._calls) >= settings.max_concurrent_calls:
            return web.json_response(
                {"error": "Another test call is in progress. Try again shortly."}, status=429
            )
        if settings.database_url is None or settings.billing_database_url is None:
            return web.json_response({"error": "The worker has no database settings."}, status=503)
        try:
            facts = await load_tenant_facts(
                settings.browser_call_tenant_slug,
                settings.database_url.get_secret_value(),
                settings.billing_database_url.get_secret_value(),
            )
        except TenantFactsError as error:
            return web.json_response({"error": f"{error}. Load the fact list first."}, status=503)
        except OSError:
            logger.exception("the database could not be reached")
            return web.json_response({"error": "The database could not be reached."}, status=503)

        room = f"web-{secrets.token_hex(6)}"
        session = CallSession(
            CallSettings(
                livekit_url=settings.livekit_url,
                token=self._token(room, AGENT_IDENTITY, facts.persona),
                room_name=room,
                model=settings.gemini_primary_model,
                max_seconds=settings.max_call_seconds,
            ),
            facts,
            self._providers.llm_streaming,
            self._providers.streaming_asr,
            self._providers.streaming_tts,
        )
        task = asyncio.create_task(self._run(session, room))
        self._calls.add(task)
        task.add_done_callback(self._calls.discard)
        return web.json_response(
            {
                "livekit_url": settings.browser_livekit_url,
                "token": self._token(room, f"caller-{secrets.token_hex(4)}", "Caller"),
                "room": room,
            }
        )

    async def page(self, _: web.Request) -> web.Response:
        return web.Response(text=_PAGE, content_type="text/html", charset="utf-8")

    async def aclose(self) -> None:
        for task in list(self._calls):
            task.cancel()
        await asyncio.gather(*self._calls, return_exceptions=True)


def add_browser_call_routes(app: web.Application, calls: BrowserCalls) -> None:
    app.router.add_get("/call", calls.page)
    app.router.add_post("/call/start", calls.start)


_PAGE: Final = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Arohha test call</title>
<style>
  body {{ font: 16px/1.5 system-ui, sans-serif; max-width: 640px; margin: 40px auto; padding: 0 16px; }}
  button {{ font: inherit; padding: 10px 22px; margin-right: 8px; cursor: pointer; }}
  #status {{ margin: 16px 0; font-weight: 600; }}
  #log p {{ margin: 6px 0; padding: 6px 10px; border-radius: 6px; background: #f1f1f1; }}
  #log p.agent {{ background: #e3f0ff; }}
  #log small {{ color: #666; margin-left: 6px; }}
</style>
</head>
<body>
<h1>Arohha test call</h1>
<p>Use Chrome or Edge with headphones. Press Start, allow the microphone, wait for the greeting,
then speak. The agent does not listen while it is speaking, so wait for it to finish.</p>
<button id="start">Start call</button><button id="stop" disabled>Hang up</button>
<div id="status">Not connected.</div>
<div id="log"></div>
<script src="{LIVEKIT_CLIENT_SCRIPT}"></script>
<script>
const startButton = document.getElementById('start');
const stopButton = document.getElementById('stop');
const statusLine = document.getElementById('status');
const log = document.getElementById('log');
let room = null;

function show(text) {{ statusLine.textContent = text; }}

function addLine(message) {{
  const line = document.createElement('p');
  line.className = message.speaker;
  line.textContent = (message.speaker === 'agent' ? 'Agent: ' : 'You: ') + message.text;
  const note = document.createElement('small');
  note.textContent = message.language || message.kind || '';
  line.appendChild(note);
  log.appendChild(line);
  line.scrollIntoView();
}}

async function start() {{
  startButton.disabled = true;
  show('Starting...');
  try {{
    const response = await fetch('/call/start', {{ method: 'POST' }});
    const call = await response.json();
    if (!response.ok) throw new Error(call.error || 'The call could not be started.');
    room = new LivekitClient.Room();
    room.on(LivekitClient.RoomEvent.TrackSubscribed, (track) => {{
      if (track.kind === 'audio') document.body.appendChild(track.attach());
    }});
    room.on(LivekitClient.RoomEvent.DataReceived, (payload) => {{
      try {{ addLine(JSON.parse(new TextDecoder().decode(payload))); }}
      catch (error) {{ console.log(error); }}
    }});
    room.on(LivekitClient.RoomEvent.Disconnected, () => {{
      show('Call ended.');
      startButton.disabled = false;
      stopButton.disabled = true;
    }});
    await room.connect(call.livekit_url, call.token);
    await room.localParticipant.setMicrophoneEnabled(true);
    await room.startAudio();
    stopButton.disabled = false;
    show('Connected to room ' + call.room + '. Wait for the greeting, then speak.');
  }} catch (error) {{
    show('Failed: ' + error.message);
    startButton.disabled = false;
    if (room) room.disconnect();
  }}
}}

startButton.addEventListener('click', start);
stopButton.addEventListener('click', () => room && room.disconnect());
</script>
</body>
</html>
"""
