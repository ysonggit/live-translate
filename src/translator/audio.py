"""Mic capture: 16 kHz mono int16 PCM into an asyncio.Queue of bytes."""
from __future__ import annotations

import argparse
import asyncio
import sys
import time

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
FRAME_MS = 100
BLOCKSIZE = SAMPLE_RATE * FRAME_MS // 1000  # 1600 samples = 100 ms


def open_stream(loop: asyncio.AbstractEventLoop,
                queue: asyncio.Queue[bytes],
                device: int | str | None = None) -> sd.RawInputStream:
    def cb(indata, frames, time_info, status):
        if status:
            print(f"[audio] {status}", file=sys.stderr)
        data = bytes(indata)
        # Drop oldest if full — never block the audio thread.
        def push():
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(data)
        loop.call_soon_threadsafe(push)

    return sd.RawInputStream(
        samplerate=SAMPLE_RATE,
        blocksize=BLOCKSIZE,
        dtype="int16",
        channels=1,
        device=device,
        callback=cb,
    )


def probe(seconds: float = 5.0, device: int | str | None = None) -> None:
    """Print rolling RMS for `seconds`. Confirms the right input is selected."""
    print(f"[probe] using device={device or 'default'}; speak now...")
    end = time.monotonic() + seconds
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                        blocksize=BLOCKSIZE, device=device) as s:
        while time.monotonic() < end:
            block, _ = s.read(BLOCKSIZE)
            rms = float(np.sqrt(np.mean(np.square(block.astype(np.float32)))))
            bars = "#" * min(40, int(rms / 50))
            print(f"\rRMS {rms:7.1f} |{bars:<40}|", end="", flush=True)
    print()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--list", action="store_true", help="list input devices")
    ap.add_argument("--device", default=None)
    args = ap.parse_args()
    if args.list:
        print(sd.query_devices())
    elif args.probe:
        probe(device=args.device)
    else:
        ap.print_help()
