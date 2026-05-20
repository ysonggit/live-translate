"""Twilio Media Streams bridge.

Two aiohttp routes:
  GET/POST /voice  — returns TwiML that forks audio and dials the target number.
  GET      /ws     — Media Streams WebSocket; decodes µ-law 8 kHz → PCM16 16 kHz
                     and pushes bytes into an asyncio.Queue[bytes].

Usage::

    bridge = TwilioBridge(target_number="+49…", port=5000)
    await bridge.start()
    # bridge.queue is an asyncio.Queue[bytes] of 16 kHz int16 PCM chunks

The queue has the same shape as audio.open_stream produces, so it can be
consumed identically by twilio_main.py.
"""
from __future__ import annotations

import asyncio
import audioop  # stdlib on ≤3.12; audioop-lts on 3.13+
import base64
import json
import os
import sys
from typing import Optional

from aiohttp import web


# Twilio sends µ-law, 8 kHz, 20 ms frames → 160 bytes raw.
# We resample to 16 kHz int16 mono (the format QwenStream expects).
_TWILIO_RATE = 8000
_TARGET_RATE = 16000


class TwilioBridge:
    def __init__(
        self,
        target_number: str,
        host: str = "0.0.0.0",
        port: int = 5000,
        stream_track: str = "outbound_track",  # audio sent TO caller = German side
        queue_maxsize: int = 50,
    ) -> None:
        self.target_number = target_number
        self.host = host
        self.port = port
        self.stream_track = stream_track
        self.queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=queue_maxsize)

        self._runner: Optional[web.AppRunner] = None
        # per-stream ratecv state; keyed by Twilio streamSid
        self._resample_state: dict[str, object] = {}

    # ------------------------------------------------------------------
    # Public lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        app = web.Application()
        app.router.add_route("GET",  "/voice", self._handle_voice)
        app.router.add_route("POST", "/voice", self._handle_voice)
        app.router.add_get("/ws", self._handle_ws)

        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, self.host, self.port)
        await site.start()
        print(f"[twilio] bridge listening on http://{self.host}:{self.port}")

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    # ------------------------------------------------------------------
    # /voice — TwiML
    # ------------------------------------------------------------------

    async def _handle_voice(self, req: web.Request) -> web.Response:
        # Determine the public WebSocket URL.
        # Prefer an explicit env var; fall back to reconstructing from Host header.
        ws_url = os.environ.get("TWILIO_WS_URL")
        if not ws_url:
            host_header = req.headers.get("Host", f"{self.host}:{self.port}")
            ws_url = f"wss://{host_header}/ws"

        twiml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<Response>"
            "<Start>"
            f'<Stream url="{ws_url}" track="{self.stream_track}"/>'
            "</Start>"
            f"<Dial>{self.target_number}</Dial>"
            "</Response>"
        )
        return web.Response(text=twiml, content_type="text/xml")

    # ------------------------------------------------------------------
    # /ws — Media Streams WebSocket
    # ------------------------------------------------------------------

    async def _handle_ws(self, req: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(req)

        stream_sid: Optional[str] = None

        async for msg in ws:
            if msg.type != web.WSMsgType.TEXT:
                continue
            try:
                data = json.loads(msg.data)
            except json.JSONDecodeError:
                continue

            event = data.get("event")

            if event == "connected":
                print("[twilio] Media Streams connected", flush=True)

            elif event == "start":
                stream_sid = data.get("streamSid") or data.get("start", {}).get("streamSid")
                self._resample_state[stream_sid] = None
                print(f"[twilio] stream started: {stream_sid}", flush=True)

            elif event == "media":
                payload = data.get("media", {}).get("payload", "")
                if not payload:
                    continue
                try:
                    pcm16 = self._decode_frame(payload, stream_sid)
                except Exception as exc:
                    print(f"[twilio] decode error: {exc}", file=sys.stderr)
                    continue
                # Drop oldest if the consumer is falling behind.
                if self.queue.full():
                    try:
                        self.queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                await self.queue.put(pcm16)

            elif event == "stop":
                print(f"[twilio] stream stopped: {stream_sid}", flush=True)
                if stream_sid in self._resample_state:
                    del self._resample_state[stream_sid]
                stream_sid = None

        return ws

    # ------------------------------------------------------------------
    # Audio conversion: µ-law 8 kHz → PCM16 16 kHz
    # ------------------------------------------------------------------

    def _decode_frame(self, b64_payload: str, stream_sid: Optional[str]) -> bytes:
        raw = base64.b64decode(b64_payload)
        # µ-law → linear PCM16 (2 bytes/sample)
        pcm8k = audioop.ulaw2lin(raw, 2)
        # 8 kHz → 16 kHz  (keep per-stream state for the IIR filter)
        state = self._resample_state.get(stream_sid)
        pcm16k, new_state = audioop.ratecv(pcm8k, 2, 1, _TWILIO_RATE, _TARGET_RATE, state)
        self._resample_state[stream_sid] = new_state
        return pcm16k
