# Connecting VIS to real WhatsApp

Goal: a patient sends a **voice note** to your WhatsApp number → the bot replies
with a **spoken voice note** (+ text), remembering the conversation.

```
Patient 🎤 ──▶ Meta WhatsApp Cloud API ──▶ POST /whatsapp/webhook ──▶ VIS pipeline
        🔊 ◀── voice-note reply ◀──────────────────────────────────────────┘
```

You need three things: a **Meta app**, a **public URL** (ngrok) pointing at your
local VIS, and four values in `.env`.

---

## 1 · Run VIS locally

```powershell
cd r:\VIS
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8080
```

Leave it running. Check http://127.0.0.1:8080/health works.

## 2 · Expose it publicly with ngrok

Meta must reach your machine over HTTPS. ngrok gives you a temporary public URL.

```powershell
# install once: https://ngrok.com/download  (free account + authtoken)
ngrok http 8080
```

Copy the HTTPS forwarding URL it prints, e.g. `https://ab12cd34.ngrok-free.app`.
Your webhook URL is that **+ `/whatsapp/webhook`**.

> ngrok's free URL changes every restart — you'll re-paste it in Meta each time.

## 3 · Create the Meta WhatsApp app

1. Go to https://developers.facebook.com → **My Apps** → **Create App** →
   type **Business**.
2. Add the **WhatsApp** product. Meta gives you a free **test number** and a
   temporary **access token** on the "API Setup" page.
3. Note these two values:
   - **Phone number ID**  → `META_PHONE_NUMBER_ID`
   - **Temporary access token** → `META_ACCESS_TOKEN`
     (valid 24h; later create a permanent System User token — see step 6.)
4. On the same page, add **your own phone number** as a recipient (test numbers
   can only message numbers you've verified).

## 4 · Fill in `.env`

```ini
META_PHONE_NUMBER_ID=<from API Setup>
META_ACCESS_TOKEN=<temporary or permanent token>
META_VERIFY_TOKEN=vis_verify          # any secret string; must match step 5
WHATSAPP_SYSTEM_PROMPT=You are Raabta, a friendly clinic receptionist. Keep replies under 35 words, spoken plainly.
```

Restart uvicorn so it picks up the new values.

## 5 · Register the webhook

1. In your Meta app → **WhatsApp → Configuration → Webhook → Edit**.
2. **Callback URL:** `https://<your-ngrok>.ngrok-free.app/whatsapp/webhook`
3. **Verify token:** the same string you put in `META_VERIFY_TOKEN` (`vis_verify`).
4. Click **Verify and save** — Meta calls your `GET /whatsapp/webhook`; it should
   succeed (VIS echoes the challenge).
5. Under **Webhook fields**, **Subscribe** to **`messages`**.

## 6 · Send a voice note 🎤

From the phone number you registered in step 3, send a **voice note** to the test
number. Within a couple of seconds you should get a spoken reply back.

Watch the uvicorn console for the pipeline logs / any errors.

---

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| "Verify and save" fails | ngrok not running, wrong URL, or `META_VERIFY_TOKEN` mismatch |
| No reply at all | Didn't subscribe to the **messages** field; or token expired (regenerate) |
| Reply is text only, no audio | Deepgram/ElevenLabs key missing or TTS errored — check console |
| "couldn't read that voice note" | Media download failed — usually an expired/invalid `META_ACCESS_TOKEN` |
| Works once then stops after a day | Temporary token expired → create a **permanent System User token** |

### Permanent token (for more than 24h of testing)
Meta **Business Settings → Users → System Users** → add a system user → assign
your app with `whatsapp_business_messaging` + `whatsapp_business_management`
permissions → **Generate token**. Put it in `META_ACCESS_TOKEN`.

---

## Notes

- **Memory** is in-process and resets when you restart uvicorn. Fine for demos;
  use Redis/DB for production (see `app/core/sessions.py`).
- The bot replies in the **same language** the patient spoke (English / Roman
  Urdu / Urdu). Urdu *voice* quality needs `ELEVENLABS_API_KEY` set.
- Free tier: Meta gives 1,000 free conversations/month.
