"""WhatsApp voice-note bot (Meta Cloud API).

Handles both message types, sharing one conversation memory per sender:

  voice note → STT → LLM → English reply = voice note | Urdu reply = Urdu text
  text       →       LLM → text reply (same language as the sender)

(Voice replies are gated by WHATSAPP_VOICE_LANGS — Urdu replies as text until
ElevenLabs is configured, since Deepgram's English voice mispronounces Urdu.)

Setup mirrors clinic-chatbot:
  1. Meta App → WhatsApp → Configuration → Webhook URL = https://<host>/whatsapp/webhook
  2. Verify token = META_VERIFY_TOKEN
  3. Subscribe to the "messages" field
  4. Set META_PHONE_NUMBER_ID, META_ACCESS_TOKEN, META_VERIFY_TOKEN in .env

Memory: each sender phone number gets its own conversation (in-memory store, see
app/core/sessions.py). Persona comes from WHATSAPP_SYSTEM_PROMPT (falls back to
DEFAULT_SYSTEM_PROMPT). When integrating into raabta, swap the store for the
clinic DB and pass the per-clinic prompt.
"""
from __future__ import annotations

import json

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse

from app.config import settings
from app.core.pipeline import VoiceRequest, run_pipeline, run_text
from app.core.sessions import SessionStore
from app.providers import get_tts

router = APIRouter(prefix="/whatsapp", tags=["WhatsApp Voice"])
META_API_BASE = "https://graph.facebook.com/v19.0"

_sessions = SessionStore(ttl_seconds=settings.SESSION_TTL_SECONDS)


# ── Webhook verification (GET) ──────────────────────────────────────────────

@router.get("/webhook")
async def verify_webhook(request: Request):
    p = request.query_params
    if p.get("hub.mode") == "subscribe" and p.get("hub.verify_token") == settings.META_VERIFY_TOKEN:
        return PlainTextResponse(p.get("hub.challenge"))
    return PlainTextResponse("Forbidden", status_code=403)


# ── Incoming messages (POST) ────────────────────────────────────────────────

@router.post("/webhook")
async def receive_webhook(request: Request):
    body = json.loads(await request.body())

    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                mtype = msg.get("type")
                wa_from = msg.get("from", "")
                await _mark_read(msg.get("id", ""))
                if mtype == "audio":
                    await _handle_voice(wa_from, msg["audio"]["id"])
                elif mtype == "text":
                    await _handle_text(wa_from, msg["text"]["body"].strip())
                # other types (image, sticker, …) are ignored

    return {"status": "ok"}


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
        audio = await get_tts().synthesize(text, language=language)
        media_id = await _upload_media(audio.data, "audio/mpeg")
        if media_id:
            await _send_audio(wa_from, media_id)
            return
    except Exception:
        pass
    # Safety net: never leave the patient in silence if TTS/upload fails.
    await _send_text(wa_from, text)


# ── Meta media helpers ──────────────────────────────────────────────────────

def _auth() -> dict:
    return {"Authorization": f"Bearer {settings.META_ACCESS_TOKEN}"}


async def _download_media(media_id: str) -> tuple[bytes, str]:
    async with httpx.AsyncClient(timeout=30) as client:
        meta = await client.get(f"{META_API_BASE}/{media_id}", headers=_auth())
        if meta.status_code != 200:
            return b"", ""
        info = meta.json()
        url, mime = info.get("url"), info.get("mime_type", "audio/ogg")
        media = await client.get(url, headers=_auth())
        if media.status_code != 200:
            return b"", ""
        return media.content, mime


async def _upload_media(data: bytes, mime: str) -> str:
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            f"{META_API_BASE}/{settings.META_PHONE_NUMBER_ID}/media",
            headers=_auth(),
            data={"messaging_product": "whatsapp", "type": mime},
            files={"file": ("reply.mp3", data, mime)},
        )
    return resp.json().get("id", "") if resp.status_code == 200 else ""


async def _mark_read(message_id: str):
    """Show the blue ticks so the sender knows the bot got their note."""
    if not message_id or not settings.META_PHONE_NUMBER_ID or not settings.META_ACCESS_TOKEN:
        return
    async with httpx.AsyncClient(timeout=10) as client:
        await client.post(
            f"{META_API_BASE}/{settings.META_PHONE_NUMBER_ID}/messages",
            headers={**_auth(), "Content-Type": "application/json"},
            json={"messaging_product": "whatsapp", "status": "read", "message_id": message_id},
        )


async def _send_audio(to: str, media_id: str):
    await _send(to, {"type": "audio", "audio": {"id": media_id}})


async def _send_text(to: str, body: str):
    if body:
        await _send(to, {"type": "text", "text": {"body": body}})


async def _send(to: str, payload: dict):
    if not settings.META_PHONE_NUMBER_ID or not settings.META_ACCESS_TOKEN:
        return
    async with httpx.AsyncClient(timeout=15) as client:
        await client.post(
            f"{META_API_BASE}/{settings.META_PHONE_NUMBER_ID}/messages",
            headers={**_auth(), "Content-Type": "application/json"},
            json={"messaging_product": "whatsapp", "to": to, **payload},
        )
