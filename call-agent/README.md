# VIS Call Agent

A self-hosted real-time voice agent for **WhatsApp Business Calling**, built on
[Pipecat](https://docs.pipecat.ai). It owns the live audio (WebRTC) and the
streaming STT/TTS; it does **not** contain booking logic. Every patient utterance
is sent to the clinic's shared brain (`/whatsapp/call/turn` → `handle_turn`), so
live calls book appointments exactly like web chat, WhatsApp text and voice notes.

```
Patient WhatsApp call
   → Meta `calls` webhook (SDP offer)
   → Pipecat SmallWebRTC transport (pre_accept → accept, sends SDP answer)
   → VAD → Deepgram STT → ClinicBrainProcessor ──HTTP──► clinic /whatsapp/call/turn
                                                          (handle_turn books in DB)
   ← Deepgram TTS ← reply text ◄──────────────────────────┘
```

## Why self-hosted Pipecat
Zero platform per-minute fee (same cost model as self-hosted LiveKit); you pay
only your VPS + Deepgram/LLM usage + Meta's call rate. Pipecat has first-class
WhatsApp Calling support; LiveKit does not yet.

## Files
| File | Purpose |
|------|---------|
| `bot.py` | Pipeline + transport + runner entrypoint. |
| `brain.py` | `ClinicBrainProcessor` — the bridge to the clinic brain (the stable, custom part). |
| `requirements.txt` | Pipecat + deps (pin after first install). |
| `.env.example` | Copy to `.env` and fill in. |
| `Dockerfile` | Includes the media libs aiortc needs. |

## Run it — browser test (no WhatsApp number needed)
You can build and test the whole STT → brain → TTS loop before your real number
is verified.

```powershell
cd r:\VIS\call-agent
python -m venv .venv ; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env      # then fill DEEPGRAM_API_KEY, CLINIC_API_URL, etc.
python bot.py
```
Open the local client URL it prints (default **http://localhost:7860**), allow the
mic, and talk. You should hear the greeting, then spoken replies from the clinic
brain. Set `TEST_CALLER` to a number that exists in your clinic to exercise the
returning-patient path.

> Make sure the **clinic** is running and reachable at `CLINIC_API_URL`, and that
> `CLINIC_API_KEY` here equals the clinic's `VIS_API_KEY`.

## Connect WhatsApp (once your REAL number has calling enabled)
1. Register a real number on your WABA, complete Business Verification, reach
   **TIER_10K+**, and **enable calling** (the `+1 555…` test number can't call).
2. Fill `WHATSAPP_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_WEBHOOK_VERIFICATION_TOKEN`,
   and `WHATSAPP_PHONE_NUMBER_ID` in `.env`.
3. In your Meta app, subscribe the **`calls`** webhook field and point it at this
   runner's public URL (use ngrok for local: `ngrok http 7860`).
4. Pipecat's SmallWebRTC transport performs the verified `pre_accept` → `accept`
   SDP handshake automatically.

### WhatsApp caller id (TODO when wiring real calls)
For browser tests the caller is `TEST_CALLER`. For real calls, extract the
caller's number from the WhatsApp call metadata and pass it into
`ClinicBrainProcessor(caller=...)` so the clinic session + booking use the real
patient number. See `bot.py:bot()`.

## Urdu voice
Deepgram Aura is English. For natural Pakistani-accent Urdu, add an ElevenLabs TTS
service and pick the backend by the `language` the brain returns (English →
Deepgram, Urdu → ElevenLabs) — mirrors the routing TTS already in VIS.

## Latency tips
- Host **in-region** (Mumbai/Bahrain/Singapore), not US/EU.
- Tune `SileroVADAnalyzer` endpointing for Urdu/English pause patterns.
- `handle_turn` is the main cost (~1–1.5s); if it feels slow, speak a short filler
  ("one moment…") while it runs.

## Cost model
No Pipecat/LiveKit platform fee (self-hosted). You pay: VPS + Deepgram STT/TTS +
your LLM (Groq, cheap) + Meta's per-minute call rate. Far below Twilio+VAPI.

## Deploy alongside the clinic (one box)
Add to the same `docker-compose.yml` as the clinic + Postgres so one
`docker-compose up` runs everything:

```yaml
  call-agent:
    build: ./VIS/call-agent      # adjust path to this folder
    env_file: ./VIS/call-agent/.env
    ports:
      - "7860:7860"
    # CLINIC_API_URL=http://clinic:8000  (use the compose service name)
    depends_on:
      - clinic
```

## Version caveat
Pipecat changes fast. After it runs, pin: `pip freeze > requirements.lock.txt`.
If an upgrade breaks imports in `bot.py`, re-check the
[Pipecat docs](https://docs.pipecat.ai); `brain.py` is independent of those changes.
