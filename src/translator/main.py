"""Entrypoint: mic -> Qwen3-LiveTranslate -> browser overlay.

Everything runs on one asyncio event loop.  No Tk, no threading hacks.
"""
from __future__ import annotations

import asyncio
import signal
import sys
import time
from statistics import median

from .audio import open_stream
from .qwen_stream import QwenStream
from .ui import Overlay


def _percentile(xs: list[float], p: float) -> float:
    if not xs:
        return float("nan")
    xs = sorted(xs)
    k = max(0, min(len(xs) - 1, int(round((p / 100) * (len(xs) - 1)))))
    return xs[k]


async def _async_main() -> None:
    loop = asyncio.get_running_loop()
    overlay = Overlay()

    # Graceful shutdown on Ctrl-C / SIGTERM.
    stop_evt = asyncio.Event()

    def _shutdown():
        stop_evt.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _shutdown)

    audio_q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=20)
    stream = QwenStream()
    stream.start()

    sid_start: dict[int, float] = {}
    first_zh_latency: list[float] = []

    pcm_stream = open_stream(loop, audio_q)
    pcm_stream.start()

    async def pump_audio():
        while not stop_evt.is_set():
            pcm = await audio_q.get()
            stream.send(pcm)

    async def pump_events():
        async for seg in stream.events():
            if seg.sentence_id not in sid_start:
                sid_start[seg.sentence_id] = seg.t_recv
            if seg.zh and seg.sentence_id in sid_start:
                first_zh_latency.append(seg.t_recv - sid_start[seg.sentence_id])
                sid_start.pop(seg.sentence_id, None)
            overlay.update(seg.sentence_id, seg.de, seg.zh, seg.is_end)

    audio_task = asyncio.create_task(pump_audio())
    event_task = asyncio.create_task(pump_events())
    serve_task = asyncio.create_task(overlay.serve())

    await stop_evt.wait()
    print("\n[main] shutting down...")

    # Cancel all tasks first, then clean up resources.
    for t in (audio_task, event_task, serve_task):
        t.cancel()
    await asyncio.gather(audio_task, event_task, serve_task,
                         return_exceptions=True)

    pcm_stream.stop()
    pcm_stream.close()
    stream.stop()

    if first_zh_latency:
        p50 = median(first_zh_latency) * 1000
        p95 = _percentile(first_zh_latency, 95) * 1000
        print(f"[latency] sentences={len(first_zh_latency)} "
              f"p50={p50:.0f} ms  p95={p95:.0f} ms")
    else:
        print("[latency] no sentences captured")


def main() -> None:
    try:
        asyncio.run(_async_main())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
