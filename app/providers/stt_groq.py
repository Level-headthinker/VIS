"""Groq Whisper speech-to-text.

Uses ``whisper-large-v3-turbo`` by default — strongest open option for Urdu /
Roman-Urdu audio and effectively free on Groq's tier. Accepts any audio bytes
(WhatsApp sends OGG/Opus); Whisper handles the container.
"""
from __future__ import annotations

import io

from groq import AsyncGroq

from app.config import settings
from app.providers.base import STTProvider, Transcript


class GroqWhisperSTT(STTProvider):
    def __init__(self, api_key: str | None = None, model: str | None = None):
        self._client = AsyncGroq(api_key=api_key or settings.GROQ_API_KEY)
        self._model = model or settings.STT_MODEL

    async def transcribe(
        self, audio: bytes, *, mime_type: str, language: str | None = None
    ) -> Transcript:
        # Groq's SDK takes a (filename, fileobj) tuple; extension hints the decoder.
        ext = _ext_for(mime_type)
        buf = io.BytesIO(audio)
        buf.name = f"audio.{ext}"

        kwargs: dict = {
            "model": self._model,
            "file": buf,
            "response_format": "verbose_json",   # gives language + duration
            "temperature": 0.0,
        }
        if language:
            kwargs["language"] = language

        resp = await self._client.audio.transcriptions.create(**kwargs)

        return Transcript(
            text=(resp.text or "").strip(),
            language=getattr(resp, "language", "") or "",
            duration_s=float(getattr(resp, "duration", 0.0) or 0.0),
        )


_MIME_EXT = {
    "audio/ogg": "ogg",
    "audio/opus": "ogg",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/mp4": "m4a",
    "audio/m4a": "m4a",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/webm": "webm",
    "audio/flac": "flac",
}


def _ext_for(mime_type: str) -> str:
    return _MIME_EXT.get((mime_type or "").lower().split(";")[0].strip(), "ogg")
