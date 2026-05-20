"""Qwen3-LiveTranslate streaming client (DashScope `gummy-realtime-v1`).

Push 16 kHz int16 PCM frames into `send(pcm)`. Receive structured
`Segment` events via the async iterator returned by `events()`.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
import wave
from dataclasses import dataclass
from typing import AsyncIterator, Optional

from dotenv import load_dotenv
load_dotenv()  # must run before importing dashscope (reads env at import time)

import dashscope
from dashscope.audio.asr import (
    TranslationRecognizerCallback,
    TranslationRecognizerRealtime,
    TranscriptionResult,
    TranslationResult,
)

MODEL = "gummy-realtime-v1"
SOURCE = "de"
TARGET = "zh"
SAMPLE_RATE = 16000


@dataclass
class Segment:
    sentence_id: int
    de: str
    zh: str
    is_end: bool
    t_recv: float  # monotonic time the event was received


class _Cb(TranslationRecognizerCallback):
    def __init__(self, loop: asyncio.AbstractEventLoop,
                 queue: asyncio.Queue[Optional[Segment]]):
        self._loop = loop
        self._q = queue
        # Stash the latest DE per sentence so we can re-emit alongside late ZH.
        self._de_by_sid: dict[int, str] = {}

    def on_open(self) -> None:
        pass

    def on_close(self) -> None:
        self._loop.call_soon_threadsafe(self._q.put_nowait, None)

    def on_error(self, message) -> None:
        print(f"[qwen] error: {message}", file=sys.stderr)

    def on_event(self, request_id,
                 transcription_result: TranscriptionResult,
                 translation_result: TranslationResult,
                 usage) -> None:
        sid = -1
        de = ""
        zh = ""
        is_end = False
        if transcription_result is not None:
            sid = transcription_result.sentence_id
            de = transcription_result.text or ""
            is_end = bool(transcription_result.is_sentence_end)
            self._de_by_sid[sid] = de
        if translation_result is not None:
            tr = translation_result.get_translation(TARGET)
            if tr is not None:
                sid = tr.sentence_id if sid < 0 else sid
                zh = tr.text or ""
                is_end = is_end or bool(tr.is_sentence_end)
                # Fill DE from earlier partial if this event only had translation.
                if not de:
                    de = self._de_by_sid.get(sid, "")
        if sid < 0:
            return
        seg = Segment(sentence_id=sid, de=de, zh=zh, is_end=is_end,
                      t_recv=time.monotonic())
        self._loop.call_soon_threadsafe(self._q.put_nowait, seg)
        if is_end:
            self._de_by_sid.pop(sid, None)


class QwenStream:
    """Async wrapper around TranslationRecognizerRealtime."""

    def __init__(self) -> None:
        api_key = os.environ.get("DASHSCOPE_API_KEY")
        if not api_key:
            raise RuntimeError("DASHSCOPE_API_KEY not set (see .env.example)")
        dashscope.api_key = api_key
        # International (Singapore) endpoint by default.
        dashscope.base_http_api_url = "https://dashscope.aliyuncs.com/compatible-mode/v1"
        dashscope.base_websocket_api_url = (
            "wss://dashscope.aliyuncs.com/api-ws/v1/inference"
        )
        self._loop = asyncio.get_event_loop()
        self._queue: asyncio.Queue[Optional[Segment]] = asyncio.Queue(maxsize=200)
        self._translator: Optional[TranslationRecognizerRealtime] = None

    def start(self) -> None:
        self._translator = TranslationRecognizerRealtime(
            model=MODEL,
            format="pcm",
            sample_rate=SAMPLE_RATE,
            source_language=SOURCE,
            transcription_enabled=True,
            translation_enabled=True,
            translation_target_languages=[TARGET],
            callback=_Cb(self._loop, self._queue),
        )
        self._translator.start()

    def send(self, pcm: bytes) -> None:
        if self._translator is None:
            return
        try:
            self._translator.send_audio_frame(pcm)
        except Exception:
            # Connection may already be closing during shutdown.
            pass

    def stop(self) -> None:
        if self._translator is not None:
            try:
                self._translator.stop()
            except Exception as e:
                print(f"[qwen] stop: {e}", file=sys.stderr)
            self._translator = None

    async def events(self) -> AsyncIterator[Segment]:
        while True:
            seg = await self._queue.get()
            if seg is None:
                return
            yield seg


# --- CLI: feed a WAV file end-to-end -----------------------------------------

async def _run_file(path: str) -> None:
    with wave.open(path, "rb") as w:
        assert w.getframerate() == SAMPLE_RATE, "WAV must be 16 kHz mono int16"
        assert w.getnchannels() == 1
        pcm = w.readframes(w.getnframes())

    stream = QwenStream()
    stream.start()

    async def feeder():
        # ~100 ms chunks at 16 kHz, int16 mono → 3200 bytes
        chunk = 3200
        for i in range(0, len(pcm), chunk):
            stream.send(pcm[i:i + chunk])
            await asyncio.sleep(0.1)
        # Give the server a beat to flush, then close.
        await asyncio.sleep(1.0)
        stream.stop()

    async def printer():
        async for seg in stream.events():
            marker = "END" if seg.is_end else "..."
            print(f"[{seg.sentence_id} {marker}] DE: {seg.de}")
            print(f"        ZH: {seg.zh}")

    await asyncio.gather(feeder(), printer())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True, help="path to a 16 kHz mono WAV")
    args = ap.parse_args()
    asyncio.run(_run_file(args.file))
