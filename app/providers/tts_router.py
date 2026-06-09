"""Language-routing TTS — the cost-optimized default.

Routes each reply to the cheapest provider that sounds good for its language:

    English (en)          → Deepgram Aura-2   (cheap, ~$30/1M chars)
    Urdu (ur / ur-roman)  → ElevenLabs        (natural Urdu, ~3x cost)

So you only pay the premium when it actually buys quality. If ElevenLabs isn't
configured (no key), Urdu gracefully falls back to Deepgram rather than failing —
the demo keeps working before you sign up for ElevenLabs.
"""
from __future__ import annotations

from app.config import settings
from app.providers.base import Audio, TTSProvider
from app.providers.tts_deepgram import DeepgramTTS


class RoutingTTS(TTSProvider):
    def __init__(self):
        self._deepgram = DeepgramTTS()
        self._eleven: TTSProvider | None = None
        if settings.ELEVENLABS_API_KEY:
            # Imported lazily so a missing elevenlabs config never breaks English.
            from app.providers.tts_elevenlabs import ElevenLabsTTS
            self._eleven = ElevenLabsTTS()

    async def synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        language: str = "",
        audio_format: str = "",
    ) -> Audio:
        if language in ("ur", "ur-roman") and self._eleven is not None:
            return await self._eleven.synthesize(
                text, voice=voice, language=language, audio_format=audio_format
            )
        return await self._deepgram.synthesize(
            text, voice=voice, language=language, audio_format=audio_format
        )
