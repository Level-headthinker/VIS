"""Health + config introspection.

``/health`` is a bare liveness probe (safe to expose publicly).
``/health/detail`` shows providers/models/key-presence for wiring checks — it
goes through the API-key gate so configuration isn't leaked to the internet.
"""
from fastapi import APIRouter, Depends

from app import __version__
from app.config import settings
from app.core.auth import require_api_key

router = APIRouter(tags=["Health"])


@router.get("/")
def root():
    return {"service": "VIS — Voice Intelligence Service", "version": __version__}


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/health/detail", dependencies=[Depends(require_api_key)])
def health_detail():
    return {
        "status": "ok",
        "env": settings.ENV,
        "providers": {
            "stt": settings.STT_PROVIDER,
            "llm": settings.LLM_PROVIDER,
            "tts": settings.TTS_PROVIDER,
        },
        "models": {
            "stt": settings.STT_MODEL,
            "llm": settings.LLM_MODEL,
            "tts": settings.TTS_MODEL,
        },
        "keys_present": {
            "groq": bool(settings.GROQ_API_KEY),
            "deepgram": bool(settings.DEEPGRAM_API_KEY),
            "elevenlabs": bool(settings.ELEVENLABS_API_KEY),
            "whatsapp": bool(settings.META_ACCESS_TOKEN),
        },
        "redis": bool(settings.REDIS_URL),
    }
