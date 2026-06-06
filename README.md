# VIS — Voice Intelligence Service

A **standalone, provider-agnostic voice pipeline** (Speech-to-Text → LLM → Text-to-Speech)
exposed as a small REST API. Built to be embedded into any project — starting with
**raabta / clinic-chatbot**, reusable for anything after.

> Phase 1 (this repo): **WhatsApp voice notes** + a clean REST surface.
> Phase 2+ (planned): real-time **inbound phone calls** via LiveKit + SIP.

---

## Why this exists

`clinic-chatbot` already does text WhatsApp + voice calls (via VAPI.ai). This
service is the **cheaper, modular alternative** for the voice layer:

| Layer | Choice | Why |
|-------|--------|-----|
| STT   | **Groq Whisper** (`whisper-large-v3-turbo`) | Best Urdu / Roman-Urdu, ~free on Groq |
| LLM   | **Groq** (`llama-3.1-8b-instant`)           | Same model as clinic-chatbot, fast & cheap |
| TTS   | **Deepgram Aura-2**                          | <90 ms, ~$30/1M chars, one bill with… (see note) |

Every stage sits behind an interface (`app/providers/base.py`). **Swap a vendor by
editing one line** in `app/providers/__init__.py` + one env var. Want ElevenLabs
for nicer Urdu output later? Add `tts_elevenlabs.py`, register it, set
`TTS_PROVIDER=elevenlabs`. Nothing else changes.

---

## Architecture

```
                 ┌──────────────────────────── VIS ────────────────────────────┐
 WhatsApp        │                                                              │
 voice note ────▶│  routers/whatsapp.py ─┐                                      │
                 │                        │                                     │
 Any project     │  routers/voice.py ─────┼──▶ core/pipeline.py                 │
 (REST) ────────▶│  POST /voice/process   │      1. STT   (providers/stt_*)     │
                 │                        │      2. detect language (core/lang) │
                 │                        │      3. LLM   (providers/llm_*)      │
                 │                        │      4. TTS   (providers/tts_*)      │
                 │                        └──────────────────────────────────┐  │
                 │                                  transcript + reply + audio│  │
                 └────────────────────────────────────────────────────────────┘
```

- `app/core/pipeline.py` — the reusable orchestrator. Audio in → `VoiceResult` out.
- `app/core/language.py` — English / Roman-Urdu / Urdu-script detection + reply
  locks, **ported from clinic-chatbot** so voice and text behave identically.
- `app/providers/` — interchangeable STT / LLM / TTS implementations.
- `app/routers/` — REST endpoints + the WhatsApp webhook.

---

## Quick start

```powershell
# 1. install
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. configure
copy .env.example .env      # then fill in GROQ_API_KEY + DEEPGRAM_API_KEY

# 3a. smoke-test the pipeline on a file (no server needed)
python -m scripts.try_pipeline path\to\voice.ogg --prompt "You are a clinic receptionist."

# 3b. or run the API
uvicorn app.main:app --reload --port 8080
#    → http://127.0.0.1:8080/docs
```

Run the offline tests (no keys required):

```powershell
pytest -q
```

---

## REST API

| Method | Path                | Body                                   | Returns |
|--------|---------------------|----------------------------------------|---------|
| GET    | `/health`           | —                                      | provider/model/key status |
| POST   | `/voice/transcribe` | `file` (audio)                         | `{transcript, language, duration_s}` |
| POST   | `/voice/synthesize` | `text`, `voice?`                       | audio (mp3) |
| POST   | `/voice/process`    | `file`, `system_prompt?`, `history?` (JSON), `want_audio?`, `force_language?` | full result (JSON, audio base64) |
| GET/POST | `/whatsapp/webhook` | Meta Cloud API                       | voice-note bot |

`/voice/process?return=audio` streams the spoken reply as raw mp3 instead of JSON.

### Example: call it from another project

```python
import httpx

with open("voice.ogg", "rb") as f:
    r = httpx.post(
        "http://localhost:8080/voice/process",
        files={"file": ("voice.ogg", f, "audio/ogg")},
        data={
            "system_prompt": "You are Raabta, a clinic receptionist...",
            "history": "[]",
            "want_audio": "true",
        },
        timeout=60,
    )
data = r.json()
print(data["transcript"], "→", data["reply_text"])
# data["audio_base64"] is the spoken reply
```

This is the integration seam: raabta keeps owning the clinic DB + persona, and
just POSTs audio here with its system prompt + conversation history.

---

## Integrating with raabta / clinic-chatbot

clinic-chatbot's WhatsApp webhook currently `continue`s on non-text messages
(`type != "text"`). Two ways to add voice:

1. **Quickest** — point clinic-chatbot's webhook audio branch at
   `POST /voice/process`, passing the clinic system prompt + session history it
   already builds in `_handle_message`. Send `reply_text` back as text and/or the
   audio as a voice note.
2. **Self-contained demo** — set this service's own `/whatsapp/webhook` as the
   Meta webhook (uses `DEFAULT_SYSTEM_PROMPT`, no DB). Good for showcasing; swap
   to option 1 for production context.

---

## Roadmap

- [x] Phase 1 — WhatsApp voice notes + REST pipeline (this repo)
- [ ] Phase 2 — LiveKit Agent + browser mic demo (real-time streaming)
- [ ] Phase 3 — Inbound phone calls (LiveKit SIP)
- [ ] ElevenLabs TTS provider for premium Urdu output
- [ ] Per-caller session/history store (currently caller-supplied, stateless)

## Cost at demo scale (rough)

| Item | Usage | Cost |
|------|-------|------|
| Groq Whisper STT + LLM | low volume | ~free tier |
| Deepgram Aura-2 TTS | 500K chars | ~$15 ($200 free credits first) |
| **Total** | | **~$0–19 / month** |
