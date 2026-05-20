"""Entrypoint for Twilio-mode: Media Streams bridge -> Qwen3-LiveTranslate -> browser overlay.

Mirrors main.py but replaces audio.open_stream with the TwilioBridge queue.

Required env vars (in .env):
  DASHSCOPE_API_KEY   — Alibaba DashScope key
  TWILIO_WS_URL       — (optional) public wss:// URL for the Media Stream,
                        e.g. wss://abc123.ngrok.io/ws
                        If omitted the bridge reconstructs it from the Host header.

Run:
  python -m translator.twilio_main +4930123456
  # with AI advisor:
  python -m translator.twilio_main +4930123456 --context "我在德国买了保险，出了车祸需要理赔"
  python -m translator.twilio_main +4930123456 --context-file ./my-case.txt
  # env var TWILIO_TARGET used as fallback if no argument given
"""
from __future__ import annotations

import asyncio
import os
import signal
import sys
import time
from pathlib import Path
from statistics import median
from typing import Optional

from dotenv import load_dotenv
load_dotenv()

from .advisor import Advisor
from .qwen_stream import QwenStream
from .twilio_bridge import TwilioBridge
from .ui import Overlay


def _percentile(xs: list[float], p: float) -> float:
    if not xs:
        return float("nan")
    xs = sorted(xs)
    k = max(0, min(len(xs) - 1, int(round((p / 100) * (len(xs) - 1)))))
    return xs[k]


async def _async_main(target: str, context: Optional[str] = None) -> None:
    port = int(os.environ.get("TWILIO_BRIDGE_PORT", "5000"))

    loop = asyncio.get_running_loop()
    overlay = Overlay(context=context)

    stop_evt = asyncio.Event()

    def _shutdown():
        stop_evt.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _shutdown)

    bridge = TwilioBridge(target_number=target, port=port)
    await bridge.start()

    stream = QwenStream()
    stream.start()

    advisor: Optional[Advisor] = None
    if context:
        advisor = Advisor(context)
        await advisor.start()

    sid_start: dict[int, float] = {}
    first_zh_latency: list[float] = []

    async def pump_audio():
        while not stop_evt.is_set():
            try:
                pcm = await asyncio.wait_for(bridge.queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            stream.send(pcm)

    async def pump_events():
        async for seg in stream.events():
            if seg.sentence_id not in sid_start:
                sid_start[seg.sentence_id] = seg.t_recv
            if seg.zh and seg.sentence_id in sid_start:
                first_zh_latency.append(seg.t_recv - sid_start[seg.sentence_id])
                sid_start.pop(seg.sentence_id, None)
            overlay.update(seg.sentence_id, seg.de, seg.zh, seg.is_end)
            # When a German sentence is complete, ask the advisor.
            if seg.is_end and seg.de and advisor is not None:
                advice = await advisor.advise(seg.de)
                if advice:
                    await overlay.advise(seg.sentence_id, advice)

    audio_task = asyncio.create_task(pump_audio())
    event_task = asyncio.create_task(pump_events())
    serve_task = asyncio.create_task(overlay.serve())

    print(f"[twilio_main] bridge ready — configure Twilio Voice webhook → "
          f"https://<your-ngrok>/voice  (dial {target})")

    await stop_evt.wait()
    print("\n[twilio_main] shutting down...")

    # Stop producers FIRST so queues unblock and tasks can drain naturally.
    stream.stop()
    overlay.stop()
    if advisor:
        await advisor.stop()
    await bridge.stop()

    # Now cancel any tasks still hanging.
    for t in (audio_task, event_task, serve_task):
        t.cancel()
    await asyncio.gather(audio_task, event_task, serve_task, return_exceptions=True)

    if first_zh_latency:
        p50 = median(first_zh_latency) * 1000
        p95 = _percentile(first_zh_latency, 95) * 1000
        print(f"[latency] sentences={len(first_zh_latency)} "
              f"p50={p50:.0f} ms  p95={p95:.0f} ms")
    else:
        print("[latency] no sentences captured")


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(description="Twilio-mode live translator")
    ap.add_argument("target", nargs="?", default=os.environ.get("TWILIO_TARGET"),
                    help="E.164 number to dial, e.g. +4930123456 "
                         "(env TWILIO_TARGET as fallback)")
    ap.add_argument("--context", help="Case background text for AI advisor (Chinese or English)")
    ap.add_argument("--context-file", help="Path to a file containing case background")
    args = ap.parse_args()
    if not args.target:
        ap.error("target number required: pass as argument or set TWILIO_TARGET env var")
    ctx = args.context
    if not ctx and args.context_file:
        ctx = Path(args.context_file).read_text().strip()
    try:
        asyncio.run(_async_main(args.target, context=ctx))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
