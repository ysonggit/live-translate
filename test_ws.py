"""Test TranslationRecognizerRealtime WebSocket connection."""
from dotenv import load_dotenv
load_dotenv()

import dashscope
from dashscope.audio.asr import (
    TranslationRecognizerCallback,
    TranslationRecognizerRealtime,
    TranscriptionResult,
    TranslationResult,
)
import time

print(f"HTTP: {dashscope.base_http_api_url}")
print(f"WS:   {dashscope.base_websocket_api_url}")
print(f"Key:  {dashscope.api_key[:8]}...")


class TestCb(TranslationRecognizerCallback):
    def on_open(self):
        print("[OK] WebSocket opened — API key and endpoint work!")

    def on_close(self):
        print("[CLOSED] WebSocket closed")

    def on_error(self, message):
        print(f"[ERROR] {message}")

    def on_event(self, request_id, transcription_result, translation_result, usage):
        print(f"[EVENT] request_id={request_id}")


print("\nStarting TranslationRecognizerRealtime...")
try:
    t = TranslationRecognizerRealtime(
        model="gummy-realtime-v1",
        format="pcm",
        sample_rate=16000,
        source_language="de",
        transcription_enabled=True,
        translation_enabled=True,
        translation_target_languages=["zh"],
        callback=TestCb(),
    )
    t.start()
    time.sleep(3)
    t.stop()
    print("\nDone.")
except Exception as e:
    print(f"Exception: {e}")
