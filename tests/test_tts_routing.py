"""TTS routing — ElevenLabs is primary for ALL languages, Deepgram is fallback only.

Guards the "robotic voice" regression: voice notes must use the configured
ElevenLabs voice (Sarah) for English AND Urdu, and only degrade to Deepgram
when ElevenLabs is unconfigured or its API call fails.
"""
import pytest

from app.providers.base import Audio, TTSProvider
from app.providers.tts_router import RoutingTTS


class FakeTTS(TTSProvider):
    def __init__(self, name: str, fail: bool = False):
        self.name = name
        self.fail = fail
        self.calls: list[dict] = []

    async def synthesize(self, text, *, voice=None, language="", audio_format=""):
        self.calls.append({"text": text, "language": language, "format": audio_format})
        if self.fail:
            raise RuntimeError(f"{self.name} down")
        return Audio(data=self.name.encode(), mime_type="audio/mpeg")


def make_router(eleven: TTSProvider | None, deepgram: TTSProvider) -> RoutingTTS:
    router = RoutingTTS.__new__(RoutingTTS)  # skip __init__ (reads real settings)
    router._eleven = eleven
    router._deepgram = deepgram
    return router


@pytest.mark.asyncio
async def test_english_uses_elevenlabs():
    eleven, deepgram = FakeTTS("eleven"), FakeTTS("deepgram")
    out = await make_router(eleven, deepgram).synthesize("hello", language="en")
    assert out.data == b"eleven"
    assert not deepgram.calls, "English reply must NOT use Deepgram TTS"


@pytest.mark.asyncio
async def test_urdu_uses_elevenlabs():
    eleven, deepgram = FakeTTS("eleven"), FakeTTS("deepgram")
    out = await make_router(eleven, deepgram).synthesize("salam", language="ur")
    assert out.data == b"eleven"
    assert not deepgram.calls


@pytest.mark.asyncio
async def test_no_elevenlabs_key_falls_back_to_deepgram():
    deepgram = FakeTTS("deepgram")
    out = await make_router(None, deepgram).synthesize("hello", language="en")
    assert out.data == b"deepgram"


@pytest.mark.asyncio
async def test_elevenlabs_failure_falls_back_to_deepgram():
    eleven, deepgram = FakeTTS("eleven", fail=True), FakeTTS("deepgram")
    out = await make_router(eleven, deepgram).synthesize("hello", language="en")
    assert out.data == b"deepgram"
    assert eleven.calls, "ElevenLabs must be attempted first"


@pytest.mark.asyncio
async def test_audio_format_passes_through():
    eleven, deepgram = FakeTTS("eleven"), FakeTTS("deepgram")
    await make_router(eleven, deepgram).synthesize(
        "hello", language="en", audio_format="ogg_opus"
    )
    assert eleven.calls[0]["format"] == "ogg_opus"
