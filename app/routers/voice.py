"""REST surface any project can call.

POST /voice/transcribe   audio file                 → {transcript, language}
POST /voice/synthesize   {text}                      → audio (mp3 stream)
POST /voice/process      audio file + options        → full pipeline result

The /process endpoint is the main one: upload a voice clip, get back the
transcript, the assistant reply text, and (by default) the reply as audio
(base64). Pass ``return=audio`` to stream raw audio bytes instead of JSON.

Auth: if ``API_KEY`` is set, every endpoint here requires header ``X-API-Key``.
Blank (default) leaves the surface open so the built-in /demo keeps working.
"""
from __future__ import annotations

import base64
import json
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response

from app.config import settings
from app.core.auth import require_api_key
from app.core.pipeline import VoiceRequest, run_pipeline
from app.core.ratelimit import RateLimiter
from app.providers import get_stt, get_tts

logger = logging.getLogger(__name__)

_limiter = RateLimiter(settings.RATE_LIMIT_PER_MINUTE)


def rate_limit(request: Request) -> None:
    """Per-client-IP budget so one caller can't drain provider quotas."""
    key = request.client.host if request.client else "unknown"
    if not _limiter.allow(key):
        raise HTTPException(status_code=429, detail="Rate limit exceeded; slow down")


async def read_audio_capped(file: UploadFile) -> bytes:
    """Read an upload in chunks, rejecting anything over MAX_AUDIO_BYTES.

    A plain ``await file.read()`` would buffer an arbitrarily large body into
    memory before we could say no.
    """
    limit = settings.MAX_AUDIO_BYTES
    buf = bytearray()
    while chunk := await file.read(64 * 1024):
        buf += chunk
        if len(buf) > limit:
            raise HTTPException(
                status_code=413, detail=f"audio too large (max {limit} bytes)"
            )
    return bytes(buf)


router = APIRouter(
    prefix="/voice",
    tags=["Voice"],
    dependencies=[Depends(require_api_key), Depends(rate_limit)],
)


@router.post("/transcribe")
async def transcribe(
    file: UploadFile = File(...),
    language: str | None = Form(None),
):
    audio = await read_audio_capped(file)
    try:
        result = await get_stt().transcribe(
            audio, mime_type=file.content_type or "audio/ogg", language=language
        )
    except Exception:
        logger.exception("STT failed")
        return JSONResponse(status_code=502, content={"error": "speech-to-text failed"})
    return {
        "transcript": result.text,
        "language": result.language,
        "duration_s": result.duration_s,
    }


@router.post("/synthesize")
async def synthesize(
    text: str = Form(...),
    voice: str | None = Form(None),
    language: str = Form(""),         # lets the routing TTS pick an Urdu backend
    audio_format: str = Form(""),     # "ogg_opus" → WhatsApp-native voice note; "" → mp3
):
    try:
        audio = await get_tts().synthesize(
            text, voice=voice, language=language, audio_format=audio_format
        )
    except Exception:
        logger.exception("TTS failed")
        return JSONResponse(status_code=502, content={"error": "text-to-speech failed"})
    return Response(content=audio.data, media_type=audio.mime_type)


@router.post("/process")
async def process(
    file: UploadFile = File(...),
    system_prompt: str = Form(""),
    history: str = Form("[]"),            # JSON string: [{"role","content"}, ...]
    want_audio: bool = Form(True),
    force_language: str | None = Form(None),
    return_: str = Query("json", alias="return"),  # "json" | "audio"
):
    try:
        parsed_history = json.loads(history) if history else []
    except json.JSONDecodeError:
        return JSONResponse(
            status_code=400, content={"error": "history must be valid JSON"}
        )
    if not isinstance(parsed_history, list):
        return JSONResponse(
            status_code=400, content={"error": "history must be a JSON array"}
        )

    req = VoiceRequest(
        audio=await read_audio_capped(file),
        mime_type=file.content_type or "audio/ogg",
        system_prompt=system_prompt,
        history=parsed_history,
        want_audio=want_audio or return_ == "audio",
        force_language=force_language,
    )
    try:
        result = await run_pipeline(req)
    except Exception:
        logger.exception("pipeline failed")
        return JSONResponse(status_code=502, content={"error": "voice pipeline failed"})

    if return_ == "audio":
        if not result.audio:
            return JSONResponse(status_code=204, content=None)
        return Response(content=result.audio, media_type=result.audio_mime)

    payload = {
        "transcript": result.transcript,
        "reply_text": result.reply_text,
        "language": result.language,
        "timings_ms": result.timings_ms,
        "usage": result.usage,
    }
    if result.audio:
        payload["audio_base64"] = base64.b64encode(result.audio).decode()
        payload["audio_mime"] = result.audio_mime
    return payload
