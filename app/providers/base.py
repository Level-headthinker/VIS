"""Provider contracts.

Everything the pipeline needs is expressed as three tiny interfaces. Swap a
vendor by writing a new class that satisfies the interface and registering it in
``app/providers/__init__.py`` — no pipeline or router code changes.

Design notes
────────────
* STT/TTS work on raw ``bytes`` so they're transport-agnostic (WhatsApp OGG,
  uploaded WAV, future phone-call chunks all look the same here).
* The LLM interface is deliberately message-based (OpenAI-style) so it drops in
  next to the clinic-chatbot's existing Groq usage.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


# ── Data carried between stages ─────────────────────────────────────────────

@dataclass
class Transcript:
    text: str
    language: str = ""          # provider-detected language code, if any
    duration_s: float = 0.0     # length of the source audio (for cost/latency)


@dataclass
class Audio:
    data: bytes
    mime_type: str = "audio/mpeg"
    sample_rate: int = 0


@dataclass
class Message:
    role: str                   # "system" | "user" | "assistant"
    content: str


@dataclass
class LLMResult:
    text: str
    model: str = ""
    usage: dict = field(default_factory=dict)


# ── Provider interfaces ─────────────────────────────────────────────────────

class STTProvider(ABC):
    """Speech → text."""

    @abstractmethod
    async def transcribe(
        self, audio: bytes, *, mime_type: str, language: str | None = None
    ) -> Transcript:
        ...


class LLMProvider(ABC):
    """Messages → reply text."""

    @abstractmethod
    async def complete(
        self, messages: list[Message], *, max_tokens: int = 300, temperature: float = 0.5
    ) -> LLMResult:
        ...


class TTSProvider(ABC):
    """Text → speech.

    ``language`` is the detected code (en / ur-roman / ur). Single-vendor
    providers may ignore it; the routing provider uses it to pick a backend.
    ``audio_format`` is an optional container hint — "" for the provider default
    (mp3), or "ogg_opus" for a WhatsApp-native voice note. Providers that can't
    honour it fall back to their default and report the real mime on ``Audio``.
    """

    @abstractmethod
    async def synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        language: str = "",
        audio_format: str = "",
    ) -> Audio:
        ...
