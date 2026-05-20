# Twilio Media Streams integration — design & to-do

Future work. Not yet implemented. This doc captures the design so it can be
picked up later.

## Why

Today the translator captures the German call by listening to the iPhone's
speakerphone through the Mac microphone. That path is lossy — room noise,
speakerphone codec artifacts — and the translator is only eavesdropping on a
speaker, not part of the call.

Twilio Media Streams gives a **clean digital tap** of the call audio over a
WebSocket, and makes the translator genuinely embedded in the call path.
This sidesteps the iOS limitation that third-party apps cannot access the
audio of a native cellular call.

## Call topology — inbound-dial bridge (recommended)

```
 iPhone ──call──▶ Twilio number
                     │
                     │ Twilio fetches TwiML from your /voice endpoint
                     ▼
              <Start><Stream url="wss://.../ws"/>   ← forks call audio
              <Dial>+49…</Dial>                     ← bridges to Germany
                     │
   you ◀── bridged audio ──▶ German number (IVR / person)
                     │
                     └── forked audio ──▶ your WebSocket server
```

1. You call your Twilio number from the iPhone.
2. Twilio requests TwiML from your server's `/voice` route.
3. The TwiML starts a media stream and then dials the German number,
   bridging you through.
4. Twilio forks the call audio to your WebSocket.

**Track to capture:** to hear the *German* side, stream the
`outbound_track` — the audio Twilio sends *to you*, which includes the dialed
party. `inbound_track` would be your own voice. Verify during implementation;
`both_tracks` is the safe fallback if the direction is ambiguous.

## Audio conversion

Twilio Media Streams `media` messages carry **base64 µ-law (G.711), 8 kHz,
mono, 20 ms frames** (160 bytes/frame). Qwen3-LiveTranslate expects
**16 kHz, 16-bit PCM, mono**. So per frame:

1. base64-decode the payload.
2. µ-law → linear PCM16: `audioop.ulaw2lin(data, 2)`.
3. Resample 8 kHz → 16 kHz: `audioop.ratecv(pcm, 2, 1, 8000, 16000, state)`
   — keep the `state` per stream across frames.

> `audioop` was removed from the stdlib in Python 3.13. Add
> `audioop-lts; python_version >= "3.13"` to `pyproject.toml`, or implement a
> small NumPy resampler. The project currently runs on Python 3.11, where
> `audioop` still exists.

## New components (future code)

- **`src/translator/twilio_bridge.py`** — an aiohttp app with two routes:
  - `/voice` — returns the TwiML (`<Start><Stream>` + `<Dial>`).
  - `/ws` — Media Streams handler. Processes `connected` / `start` /
    `media` / `stop` events, decodes + resamples each `media` frame, and
    pushes 16 kHz PCM `bytes` into an `asyncio.Queue[bytes]` — the same shape
    `audio.open_stream` produces today.
- **`src/translator/twilio_main.py`** — entrypoint mirroring `main.py`, but
  swapping `audio.open_stream` for the Twilio bridge queue.

## Reused unchanged

- **`QwenStream`** (`src/translator/qwen_stream.py`) — `.start()`,
  `.send(pcm)`, `.events()`. Accepts 16 kHz int16 mono. No change needed.
- **`Overlay`** (`src/translator/ui.py`) — `.update()`, `.serve()`. No change.
- The `pump_audio` / `pump_events` / latency-logging logic in
  `src/translator/main.py` is copied and adapted into `twilio_main.py`.

## Public URL

Twilio must be able to reach your WebSocket, so it needs a public `wss://`
endpoint.

- **Dev:** `ngrok http <port>`; point the TwiML `<Stream url>` at the
  `wss://` tunnel address.
- **Prod:** deploy behind TLS somewhere reachable.

## Costs (checked 2026-05, Twilio Germany pricing, USD)

| Item | Price |
| --- | --- |
| German local number rental | ~$1.35 / mo (needs a free regulatory address/ID bundle) |
| Outbound to German landline | ~$0.0283 / min |
| Outbound to German mobile (EEA) | ~$0.0420 / min |
| Media Streams (audio fork) | ~$0.0040 / min |

A ~10-minute IVR call ≈ **$0.30–0.50** plus the monthly number rental.
A US number also works but calling Germany from it is pricier and shows a US
caller ID.

## To-do checklist

- [ ] Create a Twilio account, verify it, add a small balance.
- [ ] Buy a phone number (German local preferred — needs the regulatory
      bundle) or use the trial number.
- [ ] Add `audioop-lts; python_version >= "3.13"` to `pyproject.toml`
      dependencies.
- [ ] Implement `twilio_bridge.py`: `/voice` TwiML route + `/ws` Media
      Streams handler.
- [ ] Implement the audio helper: µ-law 8 kHz → PCM16 16 kHz, with per-stream
      `ratecv` state.
- [ ] Verify the correct stream track (`outbound_track` to hear the German
      side).
- [ ] Implement `twilio_main.py`: wire bridge queue → `QwenStream` →
      `Overlay`; copy latency logging from `main.py`.
- [ ] Set up `ngrok`; point the TwiML `<Stream url>` at the `wss://` tunnel.
- [ ] Configure the Twilio number's Voice webhook → `https://<ngrok>/voice`.
- [ ] End-to-end test: call the Twilio number, get dialed to a real German
      IVR, confirm DE/ZH subtitles appear in the browser overlay.
- [ ] Measure latency and compare against the mic-based path.
- [ ] Update `README.md` with a "Twilio mode" section.

## Out of scope

- Injecting Chinese TTS back into the call — one-way subtitles only. TTS
  played into the call would be heard by the German IVR and collide with its
  prompts.
- Server-initiated outbound calls via the Twilio REST API.
