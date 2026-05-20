"""Always-on-top subtitle overlay served in the browser via WebSocket.

A tiny aiohttp server serves an HTML page and pushes subtitle updates
over a WebSocket.  Other threads push updates via `update(seg)`, which
is queue-safe.  The server polls the queue with an asyncio task.
"""
from __future__ import annotations

import asyncio
import json
import webbrowser
from dataclasses import dataclass
from typing import Optional

from aiohttp import web

MAX_LINES = 5
HOST = "127.0.0.1"
PORT = 8765

HTML = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>DE → ZH</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    background: #111; color: #fff;
    font-family: -apple-system, "Helvetica Neue", "PingFang SC", sans-serif;
    display: flex; flex-direction: column;
    height: 100vh; overflow: hidden;
  }
  .pane {
    flex: 1; padding: 12px 16px;
    overflow-y: auto; white-space: pre-wrap; word-wrap: break-word;
  }
  #de { color: #9cf; font-size: 18px; }
  #zh { color: #fff; font-size: 20px; }
  .sep { height: 1px; background: #333; flex-shrink: 0; }
  .status {
    position: fixed; top: 8px; right: 12px;
    width: 8px; height: 8px; border-radius: 50%;
    background: #f44; transition: background 0.3s;
  }
  .status.connected { background: #4c4; }
</style>
</head>
<body>
<div class="status" id="dot"></div>
<div class="pane" id="de">Waiting for audio…</div>
<div class="sep"></div>
<div class="pane" id="zh">等待音频…</div>
<script>
const deEl = document.getElementById('de');
const zhEl = document.getElementById('zh');
const dot  = document.getElementById('dot');
let gotFirst = false;

function connect() {
  const ws = new WebSocket('ws://' + location.host + '/ws');
  ws.onopen  = () => dot.classList.add('connected');
  ws.onclose = () => { dot.classList.remove('connected'); setTimeout(connect, 1000); };
  ws.onerror = () => ws.close();
  ws.onmessage = (e) => {
    const d = JSON.parse(e.data);
    if (!gotFirst && !d.de && !d.zh) return;  // keep placeholder until real data
    gotFirst = true;
    deEl.textContent = d.de || '';
    zhEl.textContent = d.zh || '';
    deEl.scrollTop = deEl.scrollHeight;
    zhEl.scrollTop = zhEl.scrollHeight;
  };
}
connect();
</script>
</body>
</html>
"""


@dataclass
class Line:
    sid: int
    de: str
    zh: str


class Overlay:
    def __init__(self) -> None:
        self._lines: list[Line] = []
        self._ws_clients: set[web.WebSocketResponse] = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._queue: asyncio.Queue = asyncio.Queue()

    # ---- producer side (thread-safe) ----------------------------------

    def update(self, sid: int, de: str, zh: str, is_end: bool) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._queue.put_nowait,
                                            (sid, de, zh, is_end))

    def stop(self) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, None)

    # ---- web handlers -------------------------------------------------

    async def _handle_index(self, _req: web.Request) -> web.Response:
        return web.Response(text=HTML, content_type="text/html")

    async def _handle_ws(self, req: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(req)
        self._ws_clients.add(ws)
        # Send current state immediately.
        await ws.send_str(self._snapshot_json())
        try:
            async for _ in ws:
                pass  # we don't expect messages from the client
        finally:
            self._ws_clients.discard(ws)
        return ws

    # ---- internal -----------------------------------------------------

    def _apply(self, sid: int, de: str, zh: str, is_end: bool) -> None:
        for line in self._lines:
            if line.sid == sid:
                if de:
                    line.de = de
                if zh:
                    line.zh = zh
                return
        self._lines.append(Line(sid=sid, de=de, zh=zh))
        if len(self._lines) > MAX_LINES:
            self._lines = self._lines[-MAX_LINES:]

    def _snapshot_json(self) -> str:
        de_blob = "\n".join(l.de for l in self._lines)
        zh_blob = "\n".join(l.zh for l in self._lines)
        return json.dumps({"de": de_blob, "zh": zh_blob})

    async def _broadcast(self) -> None:
        msg = self._snapshot_json()
        closed = []
        for ws in self._ws_clients:
            try:
                await ws.send_str(msg)
            except Exception:
                closed.append(ws)
        for ws in closed:
            self._ws_clients.discard(ws)

    async def _drain_queue(self) -> None:
        while True:
            item = await self._queue.get()
            if item is None:
                return
            self._apply(*item)
            # Drain any buffered items before broadcasting.
            while not self._queue.empty():
                item = self._queue.get_nowait()
                if item is None:
                    return
                self._apply(*item)
            await self._broadcast()

    # ---- public entry point -------------------------------------------

    async def serve(self) -> None:
        """Start the HTTP+WS server. Call from the asyncio event loop."""
        self._loop = asyncio.get_running_loop()
        app = web.Application()
        app.router.add_get("/", self._handle_index)
        app.router.add_get("/ws", self._handle_ws)

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, HOST, PORT)
        await site.start()
        print(f"[ui] overlay at http://{HOST}:{PORT}")
        webbrowser.open(f"http://{HOST}:{PORT}")

        await self._drain_queue()

        await runner.cleanup()
