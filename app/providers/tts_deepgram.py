"""Deepgram Aura-2 text-to-speech.

Calls Deepgram's REST ``/v1/speak`` endpoint over httpx (no extra SDK needed).
Returns MP3 bytes by default — small and WhatsApp-friendly.

Voice = the ``model`` param, e.g. ``aura-2-thalia-en``. Browse voices:
https://developers.deepgram.com/docs/tts-models

NOTE on Urdu: Aura-2 voices are English-first. For Urdu/Roman-Urdu *output*
quality you'll likely swap this provider for ElevenLabs later — the interface
stays identical, so only the registry entry changes.
"""
from __future__ import annotations

import httpx

from app.config import settings
from app.providers.base import Audio, TTSProvider

_SPEAK_URL = "https://api.deepgram.com/v1/speak"


class DeepgramTTS(TTSProvider):
    def __init__(self, api_key: str | None = None, model: str | None = None):
        self._api_key = api_key or settings.DEEPGRAM_API_KEY
        self._model = model or settings.TTS_MODEL

    async def synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        language: str = "",
        audio_format: str = "",
    ) -> Audio:
        model = voice or self._model
        # "ogg_opus" → a WhatsApp-native voice note; default → mp3.
        if audio_format == "ogg_opus":
            params = {"model": model, "encoding": "opus", "container": "ogg"}
            mime = "audio/ogg"
        else:
            params = {"model": model, "encoding": "mp3"}
            mime = "audio/mpeg"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                _SPEAK_URL,
                params=params,
                headers={
                    "Authorization": f"Token {self._api_key}",
                    "Content-Type": "application/json",
                },
                json={"text": text},
            )
        resp.raise_for_status()
        return Audio(data=resp.content, mime_type=mime)
