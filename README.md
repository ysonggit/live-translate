# translator

Live German → Chinese subtitles for phone calls. Put your iPhone on
speakerphone next to your Mac, run the app, and get rolling DE/ZH subtitles
in an always-on-top window with sub-second latency.

Powered by Alibaba Cloud Model Studio's Qwen3-LiveTranslate
(`gummy-realtime-v1`).

## Quick start

```bash
./run.sh
```

First run: creates a venv, installs deps, drops a `.env` for you to fill in
(`DASHSCOPE_API_KEY=...`), then exits with instructions. Re-run it — the
overlay window opens.

On macOS, grant your terminal microphone access (System Settings →
Privacy & Security → Microphone) the first time you run it.

## Diagnostics

```bash
source .venv/bin/activate

# Sanity-check the mic — should show non-zero RMS while you speak
python -m translator.audio --probe

# Test the model on a recorded WAV
python -m translator.qwen_stream --file samples/de_ivr.wav
```

Put the iPhone on speaker next to the Mac mic, dial the German number, and
read the subtitles. Ctrl-C to quit; latency p50/p95 prints on exit.

## Layout

| File | Job |
| --- | --- |
| `src/translator/audio.py` | Mic → 16 kHz PCM frames → asyncio queue |
| `src/translator/qwen_stream.py` | DashScope `TranslationRecognizerRealtime` wrapper |
| `src/translator/ui.py` | Tkinter overlay, DE on top / ZH below |
| `src/translator/main.py` | Wires it together |
