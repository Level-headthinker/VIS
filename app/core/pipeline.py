"""The voice pipeline: audio in → audio out, with text available at every stage.

This is the reusable core. Any caller (WhatsApp webhook, REST upload, a future
phone-call handler) builds a ``VoiceRequest`` and gets a ``VoiceResult`` back.

Stages
──────
1. STT      raw audio        → transcript text
2. detect   transcript       → language code (en / ur-roman / ur)
3. LLM      prompt + history → reply text   (with a per-language lock appended)
4. TTS      reply text       → audio bytes

Each stage is timed so callers can see where latency goes.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.config import settings
from app.core.language import LANGUAGE_LOCK, WHISPER_HINT, detect_language
from app.providers import get_llm, get_stt, get_tts
from app.providers.base import Message


@dataclass
class VoiceRequest:
    audio: bytes
    mime_type: str = "audio/ogg"
    system_prompt: str = ""                          # caller persona; falls back to default
    history: list[dict] = field(default_factory=list)  # [{role, content}, ...]
    want_audio: bool = True                           # set False for transcript-only
    force_language: str | None = None                 # skip detection if given


@dataclass
class VoiceResult:
    transcript: str
    reply_text: str
    language: str
    audio: bytes = b""
    audio_mime: str = ""
    timings_ms: dict = field(default_factory=dict)
    usage: dict = field(default_factory=dict)


async def run_pipeline(req: VoiceRequest) -> VoiceResult:
    timings: dict[str, float] = {}
    t0 = time.perf_counter()

    # 1 ── STT ───────────────────────────────────────────────
    t = time.perf_counter()
    stt = get_stt()
    transcript = await stt.transcribe(
        req.audio,
        mime_type=req.mime_type,
        language=WHISPER_HINT.get(req.force_language or "", None),
    )
    timings["stt"] = _ms(t)

    text = transcript.text
    if not text:
        return VoiceResult(
            transcript="", reply_text="", language="en", timings_ms=timings
        )

    # 2 ── language ──────────────────────────────────────────
    language = req.force_language or detect_language(text)
    # The keyword detector misses short Roman-Urdu messages ("acha theek").
    # Whisper heard the actual speech, so when it says Urdu but the transcript
    # is Latin-script, trust it and reply in Roman Urdu.
    if (
        not req.force_language
        and language == "en"
        and (transcript.language or "").lower().startswith("ur")
    ):
        language = "ur-roman"

    # 3 ── LLM ───────────────────────────────────────────────
    t = time.perf_counter()
    messages = _build_messages(req.system_prompt, req.history, text, language)
    llm = get_llm()
    result = await llm.complete(messages, max_tokens=300, temperature=0.5)
    timings["llm"] = _ms(t)
    reply = result.text

    out = VoiceResult(
        transcript=text,
        reply_text=reply,
        language=language,
        timings_ms=timings,
        usage=result.usage,
    )

    # 4 ── TTS (optional) ────────────────────────────────────
    if req.want_audio and reply:
        t = time.perf_counter()
        audio = await get_tts().synthesize(reply, language=language)
        timings["tts"] = _ms(t)
        out.audio = audio.data
        out.audio_mime = audio.mime_type

    timings["total"] = _ms(t0)   # wall clock, not just the summed stages
    return out


async def run_text(
    text: str, *, system_prompt: str = "", history: list[dict] | None = None
) -> tuple[str, str]:
    """Text in → (reply_text, language). The text-chat sibling of run_pipeline.

    Same persona + language rules + memory as the voice path, minus STT/TTS — so
    a WhatsApp text chat and a voice chat share one coherent conversation.
    """
    language = detect_language(text)
    messages = _build_messages(system_prompt, history or [], text, language)
    result = await get_llm().complete(messages, max_tokens=300, temperature=0.5)
    return result.text, language


def _build_messages(
    system_prompt: str, history: list[dict], user_text: str, language: str
) -> list[Message]:
    system = (system_prompt or "").strip() or settings.DEFAULT_SYSTEM_PROMPT
    msgs = [Message("system", system)]
    # Cap context here so REST callers can't blow the window; matches the
    # server-side SessionStore cap. Skip malformed items rather than KeyError.
    # Only user/assistant survive: a "system" turn in caller-supplied history
    # would override the persona and language lock (prompt injection).
    for m in (history or [])[-settings.MAX_HISTORY_MESSAGES:]:
        role, content = m.get("role"), m.get("content")
        if role in ("user", "assistant") and content:
            msgs.append(Message(role, content))
    # Authoritative language lock as the final system turn (closest to output).
    msgs.append(Message("system", LANGUAGE_LOCK.get(language, LANGUAGE_LOCK["en"])))
    msgs.append(Message("user", user_text))
    return msgs


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)
