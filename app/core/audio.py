"""Audio format conversion helpers.

WhatsApp renders a message as a native voice note (the play-bubble with the
mic icon) only when the audio is Ogg/Opus. ElevenLabs' most widely available
output is mp3, so when a caller asks for ``ogg_opus`` and the provider could
not deliver it natively, we convert with ffmpeg.

ffmpeg is optional: if the binary is missing the caller keeps the original
bytes (WhatsApp still accepts mp3 — it just shows as an audio file instead of
a voice note). Availability is probed once and cached.
"""
from __future__ import annotations

import asyncio
import logging
import shutil

logger = logging.getLogger(__name__)

_FFMPEG: str | None | bool = False  # False = not probed yet


def ffmpeg_path() -> str | None:
    global _FFMPEG
    if _FFMPEG is False:
        _FFMPEG = shutil.which("ffmpeg")
        if not _FFMPEG:
            logger.warning(
                "ffmpeg not found — mp3→ogg/opus conversion disabled; WhatsApp "
                "replies will be audio files, not voice notes"
            )
    return _FFMPEG


async def mp3_to_ogg_opus(mp3: bytes) -> bytes | None:
    """Convert mp3 bytes to Ogg/Opus. Returns None when conversion is unavailable
    or fails — callers should fall back to the original bytes."""
    binary = ffmpeg_path()
    if not binary or not mp3:
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            binary,
            "-hide_banner", "-loglevel", "error",
            "-i", "pipe:0",
            "-c:a", "libopus", "-b:a", "32k", "-ar", "48000", "-ac", "1",
            "-f", "ogg", "pipe:1",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(proc.communicate(mp3), timeout=30)
        if proc.returncode != 0 or not out:
            logger.error("ffmpeg conversion failed: %s", (err or b"").decode(errors="replace")[:500])
            return None
        return out
    except (asyncio.TimeoutError, OSError) as e:
        logger.error("ffmpeg conversion error: %s", e)
        return None
