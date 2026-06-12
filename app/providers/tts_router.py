"""Language-routing TTS.

ElevenLabs is the PRIMARY voice for every language — one consistent voice
(Sarah by default) across English, Urdu, and Roman Urdu replies. Deepgram
Aura is kept only as a fallback so the service degrades instead of going
silent when ElevenLabs is unconfigured or down:

    ElevenLabs key set   → ElevenLabs for ALL languages
    ElevenLabs call fails→ retry via Deepgram (logged loudly, never silent)
    No ElevenLabs key    → Deepgram (warned once at startup)

Deepgram is never preferred for outbound speech — it is a robotic English-
first voice and mispronounces Urdu. STT is unaffected (Groq Whisper).
"""
from __future__ import annotations

import logging

from app.config import settings
from app.providers.base import Audio, TTSProvider
from app.providers.tts_deepgram import DeepgramTTS

logger = logging.getLogger(__name__)


class RoutingTTS(TTSProvider):
    def __init__(self):
        self._deepgram = DeepgramTTS()
        self._eleven: TTSProvider | None = None
        if settings.ELEVENLABS_API_KEY:
            # Imported lazily so a missing elevenlabs config never breaks startup.
            from app.providers.tts_elevenlabs import ElevenLabsTTS
            self._eleven = ElevenLabsTTS()
        else:
            logger.warning(
                "ELEVENLABS_API_KEY not set — TTS falling back to Deepgram Aura "
                "(robotic). Set the key to get the configured ElevenLabs voice."
            )

    async def synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        language: str = "",
        audio_format: str = "",
    ) -> Audio:
        if self._eleven is not None:
            try:
                return await self._eleven.synthesize(
                    text, voice=voice, language=language, audio_format=audio_format
                )
            except Exception:
                # Degrade, don't go silent — but make the degradation visible.
                logger.exception(
                    "ElevenLabs TTS failed (lang=%s) — falling back to Deepgram",
                    language or "?",
                )
        return await self._deepgram.synthesize(
            text, voice=voice, language=language, audio_format=audio_format
        )
