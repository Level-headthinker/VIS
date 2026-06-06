"""Health + config introspection. Lets a calling project verify VIS is wired."""
from fastapi import APIRouter

from app import __version__
from app.config import settings

router = APIRouter(tags=["Health"])


@router.get("/")
def root():
    return {"service": "VIS — Voice Intelligence Service", "version": __version__}


@router.get("/health")
def health():
    return {
        "status": "ok",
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
    }
