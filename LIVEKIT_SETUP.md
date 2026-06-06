# Real-time voice agent (LiveKit) — browser test

Goal: talk to the bot **live**, like a phone call — you speak, it speaks back in
real time, with interruptions. We test in a **browser first** (free, no phone
number). Adding a real phone number comes later (SIP).

```
You (browser mic) ⇄ LiveKit Cloud room ⇄ phone_agent.py (worker)
                                          STT(Deepgram) → LLM(Groq) → TTS(Deepgram)
```

The agent is a **worker**: it starts up and waits for someone to join a room,
then runs the live conversation. Same idea as a web server waiting for requests.

---

## 1 · Create a free LiveKit Cloud project

1. Sign up at https://cloud.livekit.io (free tier).
2. Create a project.
3. Go to **Settings → Keys** and copy three values:
   - **WebSocket URL** → `LIVEKIT_URL` (looks like `wss://xxxx.livekit.cloud`)
   - **API Key** → `LIVEKIT_API_KEY`
   - **API Secret** → `LIVEKIT_API_SECRET`

## 2 · Put them in `.env`

```ini
LIVEKIT_URL=wss://your-project.livekit.cloud
LIVEKIT_API_KEY=API...
LIVEKIT_API_SECRET=...
```

(Groq + Deepgram keys are already there from the WhatsApp setup — the agent reuses them.)

## 3 · Install the agent deps (one time)

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-agent.txt
```

## 4 · Talk to it — two ways

### Option A — Terminal (fastest sanity check)
Talk to the agent straight from your terminal mic, no browser, no cloud room:

```powershell
.\.venv\Scripts\python.exe -m agent.phone_agent console
```

Speak — it should greet you and reply out loud. Ctrl+C to stop.

### Option B — Browser playground (closer to the real thing)
1. Start the worker:
   ```powershell
   .\.venv\Scripts\python.exe -m agent.phone_agent dev
   ```
   It connects to your LiveKit project and waits ("registered worker").
2. Open the **Agents Playground**: https://agents-playground.livekit.io
3. It auto-connects using your LiveKit Cloud project (sign in with the same
   account). Click **Connect**, allow the mic, and start talking.
4. Your `dev` worker terminal will show the session logs (STT transcript, etc.).

> Tip: `dev` mode hot-reloads when you edit `phone_agent.py`.

---

## What's working vs next

- ✅ Real-time streaming pipeline: Deepgram STT → Groq LLM → Deepgram TTS
- ✅ Barge-in / interruptions (Silero VAD turn-taking)
- ✅ Multilingual STT (`nova-3` `multi`) — understands English + Urdu mid-call
- ⏳ Urdu **voice** output is English-accented until ElevenLabs is added
- ⏳ A real **phone number** (SIP trunk) — Phase 3

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| Worker won't start / "missing url" | `LIVEKIT_URL/KEY/SECRET` not set or `.env` not loaded |
| Playground can't find agent | Worker not running, or it's pointed at a different LiveKit project |
| Silence after you speak | Check Deepgram/Groq keys; watch the `dev` terminal for errors |
| Long first response | First model load — subsequent replies are fast |

## Going to a real phone number (later)

LiveKit supports inbound calls via **SIP**: you bring a number from a SIP trunk
provider (Twilio, Telnyx), point its trunk at LiveKit, and map inbound calls to
this agent. PK local numbers are scarce — you'll likely use a US/UK number.
That's Phase 3; the agent code above stays the same.
