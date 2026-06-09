"""ElevenLabs text-to-speech.

Used for natural Urdu / multilingual *output* — Whisper understands Urdu well,
but Deepgram Aura speaks it with an English accent. ElevenLabs' multilingual
models pronounce Urdu (and Urdu-script text) far more naturally.

Model: ``eleven_multilingual_v2`` (quality) or ``eleven_flash_v2_5`` (fast/cheap).
Voice: any ElevenLabs voice ID works with multilingual models; default is the
public "Rachel" voice. Browse voices in the ElevenLabs dashboard.

Note on Roman Urdu: replies in Latin-script Roman Urdu are read more
English-ishly than Urdu script. It's still better than Deepgram for ur/ur-roman;
for best results have the LLM reply in Urdu script (language "ur").
"""
from __future__ import annotations

import httpx

from app.config import settings
from app.providers.base import Audio, TTSProvider

_BASE = "https://api.elevenlabs.io/v1/text-to-speech"


class ElevenLabsTTS(TTSProvider):
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        voice_id: str | None = None,
    ):
        self._api_key = api_key or settings.ELEVENLABS_API_KEY
        self._model = model or settings.ELEVENLABS_MODEL
        self._voice = voice_id or settings.ELEVENLABS_VOICE_ID

    async def synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        language: str = "",
        audio_format: str = "",  # ElevenLabs path stays mp3; accepted for interface parity
    ) -> Audio:
        voice_id = voice or self._voice
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{_BASE}/{voice_id}",
                params={"output_format": "mp3_44100_128"},
                headers={
                    "xi-api-key": self._api_key,
                    "Content-Type": "application/json",
                },
                json={
                    "text": text,
                    "model_id": self._model,
                    "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
                },
            )
        resp.raise_for_status()
        return Audio(data=resp.content, mime_type="audio/mpeg")
