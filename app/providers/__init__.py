"""Provider registry — maps config names to implementations.

This is the *only* file that knows which concrete class is in play. To add a
vendor: write the class, add it to the dict, set the env var. Nothing else moves.

Providers are built lazily and cached so we don't construct API clients (or fail
on missing keys) until a stage is actually used.
"""
from __future__ import annotations

from functools import lru_cache

from app.config import settings
from app.providers.base import LLMProvider, STTProvider, TTSProvider

# name → factory. Factories are zero-arg; they read settings themselves.
_STT = {
    "groq": lambda: _import("stt_groq", "GroqWhisperSTT"),
}
_LLM = {
    "groq": lambda: _import("llm_groq", "GroqLLM"),
}
_TTS = {
    "deepgram": lambda: _import("tts_deepgram", "DeepgramTTS"),
    "elevenlabs": lambda: _import("tts_elevenlabs", "ElevenLabsTTS"),
    "router": lambda: _import("tts_router", "RoutingTTS"),
}


def _import(module: str, cls: str):
    mod = __import__(f"app.providers.{module}", fromlist=[cls])
    return getattr(mod, cls)()


@lru_cache(maxsize=1)
def get_stt() -> STTProvider:
    return _select(_STT, settings.STT_PROVIDER, "STT")


@lru_cache(maxsize=1)
def get_llm() -> LLMProvider:
    return _select(_LLM, settings.LLM_PROVIDER, "LLM")


@lru_cache(maxsize=1)
def get_tts() -> TTSProvider:
    return _select(_TTS, settings.TTS_PROVIDER, "TTS")


def _select(table: dict, name: str, kind: str):
    try:
        return table[name]()
    except KeyError:
        raise ValueError(
            f"Unknown {kind} provider {name!r}. Available: {sorted(table)}"
        )
