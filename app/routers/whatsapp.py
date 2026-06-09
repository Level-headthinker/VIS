"""WhatsApp voice-note bot (Meta Cloud API).

Handles both message types, sharing one conversation memory per sender:

  voice note → STT → LLM → English reply = voice note | Urdu reply = Urdu text
  text       →       LLM → text reply (same language as the sender)

(Voice replies are gated by WHATSAPP_VOICE_LANGS — Urdu replies as text until
ElevenLabs is configured, since Deepgram's English voice mispronounces Urdu.)

Reliability: the webhook verifies Meta's signature, replies 200 *immediately*,
and does STT/LLM/TTS in a background task so Meta never times out and retries.
Each message id is processed once (de-duped) so a retry can't double-reply.

Setup mirrors clinic-chatbot:
  1. Meta App → WhatsApp → Configuration → Webhook URL = https://<host>/whatsapp/webhook
  2. Verify token = META_VERIFY_TOKEN
  3. Subscribe to the "messages" field
  4. Set META_PHONE_NUMBER_ID, META_ACCESS_TOKEN, META_VERIFY_TOKEN in .env
     (and META_APP_SECRET to enable signature verification)

Memory: each sender phone number gets its own conversation (in-memory store, see
app/core/sessions.py). Persona comes from WHATSAPP_SYSTEM_PROMPT (falls back to
DEFAULT_SYSTEM_PROMPT). When integrating into raabta, swap the store for the
clinic DB and pass the per-clinic prompt.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging

import httpx
from fastapi import APIRouter, BackgroundTasks, Header, Request
from fastapi.responses import PlainTextResponse

from app.config import settings
from app.core.pipeline import VoiceRequest, run_pipeline, run_text
from app.core.sessions import SeenStore, SessionStore
from app.providers import get_tts

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/whatsapp", tags=["WhatsApp Voice"])
META_API_BASE = "https://graph.facebook.com/v19.0"

_sessions = SessionStore(ttl_seconds=settings.SESSION_TTL_SECONDS)
_seen = SeenStore()   # message-id de-dup, guards against Meta retries


# ── Webhook verification (GET) ──────────────────────────────────────────────

@router.get("/webhook")
async def verify_webhook(request: Request):
    p = request.query_params
    if p.get("hub.mode") == "subscribe" and p.get("hub.verify_token") == settings.META_VERIFY_TOKEN:
        return PlainTextResponse(p.get("hub.challenge"))
    return PlainTextResponse("Forbidden", status_code=403)


# ── Incoming messages (POST) ────────────────────────────────────────────────

def _signature_ok(raw: bytes, header: str | None) -> bool:
    """Verify Meta's X-Hub-Signature-256 against META_APP_SECRET.

    When no secret is configured we skip (and warn) so the demo still runs.
    """
    if not settings.META_APP_SECRET:
        logger.warning("META_APP_SECRET unset — skipping webhook signature check")
        return True
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(
        settings.META_APP_SECRET.encode(), raw, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


@router.post("/webhook")
async def receive_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_hub_signature_256: str | None = Header(default=None),
):
    raw = await request.body()

    if not _signature_ok(raw, x_hub_signature_256):
        logger.warning("rejected webhook: bad signature")
        return PlainTextResponse("Forbidden", status_code=403)

    try:
        body = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        logger.warning("rejected webhook: invalid JSON body")
        return PlainTextResponse("Bad Request", status_code=400)

    # Schedule the slow work (STT/LLM/TTS) and return 200 right away so Meta
    # doesn't time out and redeliver. De-dup by message id so retries no-op.
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            for msg in change.get("value", {}).get("messages", []):
                if _seen.seen(msg.get("id", "")):
                    continue
                background_tasks.add_task(_process_message, msg)

    return {"status": "ok"}


async def _process_message(msg: dict) -> None:
    """Route one inbound message. Runs in the background; never raises."""
    mtype = msg.get("type")
    wa_from = msg.get("from", "")
    try:
        await _mark_read(msg.get("id", ""))
        if mtype == "audio":
            await _handle_voice(wa_from, msg["audio"]["id"])
        elif mtype == "text":
            await _handle_text(wa_from, msg["text"]["body"].strip())
        # other types (image, sticker, …) are ignored
    except Exception:
        logger.exception("failed to process %s message from %s", mtype, wa_from)


async def _handle_text(wa_from: str, text: str):
    """Text in → text reply, sharing the sender's voice+text conversation memory."""
    if not text:
        return
    reply, _lang = await run_text(
        text,
        system_prompt=settings.WHATSAPP_SYSTEM_PROMPT or settings.DEFAULT_SYSTEM_PROMPT,
        history=_sessions.history(wa_from),
    )
    _sessions.append(wa_from, text, reply)
    await _send_text(wa_from, reply)


async def _handle_voice(wa_from: str, media_id: str):
    audio, mime = await _download_media(media_id)
    if not audio:
        await _send_text(wa_from, "Sorry, I couldn't read that voice note. Please try again.")
        return

    # Transcribe + reason first. Skip TTS here — we decide per-language below
    # whether a voice note is even wanted (saves a TTS call for text replies).
    result = await run_pipeline(
        VoiceRequest(
            audio=audio,
            mime_type=mime,
            system_prompt=settings.WHATSAPP_SYSTEM_PROMPT or settings.DEFAULT_SYSTEM_PROMPT,
            history=_sessions.history(wa_from),     # this sender's prior turns
            want_audio=False,
        )
    )

    if not result.transcript:
        await _send_text(wa_from, "I couldn't hear anything in that message. Could you resend it?")
        return

    # Remember this exchange for the sender's next message.
    _sessions.append(wa_from, result.transcript, result.reply_text)

    # Reply mode by language:
    #   • voice-languages (default English) → voice note
    #   • everything else (Urdu) → text, because Deepgram's English voice
    #     mispronounces Urdu. Flip via WHATSAPP_VOICE_LANGS once ElevenLabs is set.
    if result.language in settings.whatsapp_voice_langs:
        await _reply_voice(wa_from, result.reply_text, result.language)
    else:
        await _send_text(wa_from, result.reply_text)


async def _reply_voice(wa_from: str, text: str, language: str):
    """Synthesize `text` and send it as a WhatsApp voice note (text fallback)."""
    if not text:
        return
    try:
        # Request OGG/Opus so it lands as a true push-to-talk voice note.
        audio = await get_tts().synthesize(text, language=language, audio_format="ogg_opus")
        media_id = await _upload_media(audio.data, audio.mime_type)
        if media_id:
            await _send_audio(wa_from, media_id)
            return
        logger.warning("voice reply upload returned no media id; falling back to text")
    except Exception:
        logger.exception("voice reply failed; falling back to text")
    # Safety net: never leave the patient in silence if TTS/upload fails.
    await _send_text(wa_from, text)


# ── Meta media helpers ──────────────────────────────────────────────────────

def _auth() -> dict:
    return {"Authorization": f"Bearer {settings.META_ACCESS_TOKEN}"}


async def _download_media(media_id: str) -> tuple[bytes, str]:
    async with httpx.AsyncClient(timeout=30) as client:
        meta = await client.get(f"{META_API_BASE}/{media_id}", headers=_auth())
        if meta.status_code != 200:
            logger.warning("media lookup failed (%s): %s", meta.status_code, meta.text)
            return b"", ""
        info = meta.json()
        url, mime = info.get("url"), info.get("mime_type", "audio/ogg")
        media = await client.get(url, headers=_auth())
        if media.status_code != 200:
            logger.warning("media download failed (%s)", media.status_code)
            return b"", ""
        return media.content, mime


async def _upload_media(data: bytes, mime: str) -> str:
    ext = "ogg" if "ogg" in mime else "mp3"
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            f"{META_API_BASE}/{settings.META_PHONE_NUMBER_ID}/media",
            headers=_auth(),
            data={"messaging_product": "whatsapp", "type": mime},
            files={"file": (f"reply.{ext}", data, mime)},
        )
    if resp.status_code != 200:
        logger.warning("media upload failed (%s): %s", resp.status_code, resp.text)
        return ""
    return resp.json().get("id", "")


async def _mark_read(message_id: str):
    """Show the blue ticks so the sender knows the bot got their note.

    Best-effort: a read receipt is a courtesy, so a failure here (network blip,
    timeout, Meta hiccup) must never abort processing or block the actual reply.
    """
    if not message_id or not settings.META_PHONE_NUMBER_ID or not settings.META_ACCESS_TOKEN:
        return
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{META_API_BASE}/{settings.META_PHONE_NUMBER_ID}/messages",
                headers={**_auth(), "Content-Type": "application/json"},
                json={"messaging_product": "whatsapp", "status": "read", "message_id": message_id},
            )
        if resp.status_code != 200:
            logger.warning("mark-read failed (%s): %s", resp.status_code, resp.text)
    except Exception as e:  # noqa: BLE001 — read receipt is non-critical
        logger.warning("mark-read error (ignored): %s", e)


async def _send_audio(to: str, media_id: str):
    await _send(to, {"type": "audio", "audio": {"id": media_id}})


async def _send_text(to: str, body: str):
    if body:
        await _send(to, {"type": "text", "text": {"body": body}})


async def _send(to: str, payload: dict):
    if not settings.META_PHONE_NUMBER_ID or not settings.META_ACCESS_TOKEN:
        logger.info("Meta creds unset — would send to %s: %s", to, payload.get("type"))
        return
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(
            f"{META_API_BASE}/{settings.META_PHONE_NUMBER_ID}/messages",
            headers={**_auth(), "Content-Type": "application/json"},
            json={"messaging_product": "whatsapp", "to": to, **payload},
        )
    if resp.status_code != 200:
        logger.warning("send (%s) failed (%s): %s", payload.get("type"), resp.status_code, resp.text)
