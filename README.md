# translator

Live German → Chinese subtitles for phone calls. Put your iPhone on
speakerphone next to your Mac, run the app, and get rolling DE/ZH subtitles
in a browser overlay with sub-second latency.

Powered by Alibaba Cloud Model Studio's Qwen3-LiveTranslate
(`gummy-realtime-v1`).

## Region: why only the Beijing (mainland) endpoint works

DashScope runs as three **separate, isolated deployments**, each with its own
console, its own API keys, and its own model catalog:

| Region | Endpoint host | Console |
| --- | --- | --- |
| China (mainland) | `dashscope.aliyuncs.com` | bailian.console.aliyun.com |
| International | `dashscope-intl.aliyuncs.com` | modelstudio.console.alibabacloud.com |
| US | `dashscope-us.aliyuncs.com` | — |

Keys are **not interchangeable** across regions, and — more importantly — the
*model catalogs differ*. The `gummy` speech family (which is what
Qwen3-LiveTranslate's `gummy-realtime-v1` belongs to) is currently published
**only in the China mainland catalog**. The International (Singapore) and US
deployments expose the Qwen text/multimodal models but not `gummy-realtime-v1`.

Because of this, [`qwen_stream.py`](src/translator/qwen_stream.py) points at
the **mainland** endpoint (`dashscope.aliyuncs.com`). Calling
`gummy-realtime-v1` on the International or US endpoint fails with a
`Model not exist` error. You therefore need a **mainland Bailian account**
and an API key from bailian.console.aliyun.com.

**Fallback if you can't get a mainland key:** `qwen-omni-realtime` *is*
available on the International endpoint and does speech-in → text-out, but it
has a different API surface and would require rewriting `qwen_stream.py`.

## Quick start

```bash
./run.sh
```

First run: creates a venv, installs deps, drops a `.env` for you to fill in
(`DASHSCOPE_API_KEY=...`), then exits with instructions. Re-run it — the
overlay opens in your browser at `http://127.0.0.1:8765`.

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
| `src/translator/ui.py` | Browser overlay (aiohttp + WebSocket), DE on top / ZH below |
| `src/translator/main.py` | Wires mic mode together |
| `src/translator/twilio_bridge.py` | Twilio Media Streams bridge (`/voice` TwiML + `/ws` handler) |
| `src/translator/twilio_main.py` | Twilio-mode entrypoint |
| `src/translator/advisor.py` | AI call advisor — suggests IVR key presses / German replies from case context |

## Twilio mode

Twilio Media Streams gives a clean digital tap of the call audio over a
WebSocket — no speakerphone, no room noise.

**How it works:**

```
iPhone ──call──▶ Twilio number
                    │  fetches TwiML from /voice
                    ▼
             <Start><Stream url="wss://…/ws"/>
             <Dial>+49…</Dial>          ← bridges you through to Germany
                    │
   you ◀── bridged audio ──▶ German number
                    │
                    └── forked audio ──▶ your /ws (bridge → QwenStream → overlay)
```

### Setup

1. **Install dependencies** (adds `audioop-lts` for Python 3.13+):

   ```bash
   ./run.sh   # or: pip install -e .
   ```

2. **Configure `.env`** — copy `.env.example` and fill in:

   ```
   DASHSCOPE_API_KEY=<your key>
   TWILIO_TARGET=+49XXXXXXXXX     # German number to dial through
   TWILIO_WS_URL=wss://abc123.ngrok.io/ws   # public wss:// (see below)
   ```

3. **Expose the bridge publicly** with ngrok (Twilio must reach it):

   ```bash
   ngrok http 5000
   # copy the wss://…ngrok.io URL → TWILIO_WS_URL in .env
   ```

4. **Configure the Twilio number's Voice webhook:**
   Twilio Console → Phone Numbers → your number → Voice Configuration →
   A call comes in → Webhook → `https://<ngrok-host>/voice`

5. **Start the bridge:**

   ```bash
   source .venv/bin/activate
   python -m translator.twilio_main
   ```

6. **Call your Twilio number** from your iPhone. The overlay will show
   DE/ZH subtitles of the German side of the call in real time.

## AI advisor (optional)

Both modes accept a `--context` / `--context-file` argument with case
background. When a German sentence completes, `advisor.py` asks `qwen-plus`
what to do next (which IVR key to press, or a German reply to say) and shows
it in the overlay.

```bash
python -m translator.main --context-file case-context.txt
python -m translator.twilio_main +4930123456 --context-file case-context.txt
```
