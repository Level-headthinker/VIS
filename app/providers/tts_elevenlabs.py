"""ElevenLabs text-to-speech — the primary outbound voice.

One consistent voice (Sarah, ``EXAVITQu4vr4xnSDxMaL``, set via
``ELEVENLABS_VOICE_ID``) for English, Urdu, and Roman Urdu. The multilingual
models pronounce Urdu far more naturally than English-first voices.

Model: ``eleven_multilingual_v2`` (quality) or ``eleven_flash_v2_5`` (fast/cheap).

WhatsApp voice notes: callers pass ``audio_format="ogg_opus"``. We first ask
ElevenLabs for native Opus (``opus_48000_64``); if the account tier rejects
that, we fetch mp3 and convert with ffmpeg; if ffmpeg is missing too, we
return mp3 (WhatsApp shows it as an audio file rather than a voice note —
degraded, but delivered).

Note on Roman Urdu: Latin-script Roman Urdu is read more English-ishly than
Urdu script. For best results have the LLM reply in Urdu script ("ur").
"""
from __future__ import annotations

import logging

from app.config import settings
from app.core.audio import mp3_to_ogg_opus
from app.core.http import post_with_retry
from app.providers.base import Audio, TTSProvider

logger = logging.getLogger(__name__)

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

    async def _request(self, text: str, voice_id: str, output_format: str):
        resp = await post_with_retry(
            f"{_BASE}/{voice_id}",
            params={"output_format": output_format},
            headers={
                "xi-api-key": self._api_key,
                "Content-Type": "application/json",
            },
            json={
                "text": text,
                "model_id": self._model,
                "voice_settings": {
                    "stability": 0.5,
                    "similarity_boost": 0.75,
                    "style": 0.0,
                    "use_speaker_boost": True,
                },
            },
        )
        resp.raise_for_status()
        return resp

    async def synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        language: str = "",
        audio_format: str = "",
    ) -> Audio:
        voice_id = voice or self._voice

        if audio_format == "ogg_opus":
            # 1st choice: native Ogg/Opus straight from ElevenLabs.
            try:
                resp = await self._request(text, voice_id, "opus_48000_64")
                return Audio(data=resp.content, mime_type="audio/ogg")
            except Exception:
                logger.warning(
                    "ElevenLabs native opus unavailable — falling back to mp3+ffmpeg"
                )
            # 2nd choice: mp3 + local ffmpeg conversion.
            resp = await self._request(text, voice_id, "mp3_44100_128")
            converted = await mp3_to_ogg_opus(resp.content)
            if converted:
                return Audio(data=converted, mime_type="audio/ogg")
            # Last resort: deliver mp3 (audio file, not a voice-note bubble).
            return Audio(data=resp.content, mime_type="audio/mpeg")

        resp = await self._request(text, voice_id, "mp3_44100_128")
        return Audio(data=resp.content, mime_type="audio/mpeg")
