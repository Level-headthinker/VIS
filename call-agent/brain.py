"""ClinicLLMService — the clinic's shared brain dressed as a Pipecat LLM.

Earlier this was a mid-pipeline FrameProcessor, which bypassed Pipecat's
turn-taking and interruption machinery (the bot talked over the caller and split
one sentence into several replies). The correct integration is a custom
``LLMService`` that drops into the *standard* LLM position:

    transport.input() → stt → user_aggregator(VAD) → ClinicLLMService → tts → ...

That way VAD-based end-of-turn detection, barge-in/interruptions, and the
user/assistant context aggregators all work exactly as they do with a normal
LLM. Instead of calling an LLM, each completed user turn is POSTed to the clinic
``/whatsapp/call/turn`` endpoint (which runs ``handle_turn`` and books in the DB)
and the reply is spoken. Conversation memory lives in the clinic session keyed by
the caller; the local context is used only to read the latest user turn.

Interruptions: this mirrors the built-in services — the reply is produced inline
inside ``process_frame`` for the ``LLMContextFrame``. When the caller barges in,
Pipecat cancels this processor's in-flight frame task and flushes the TTS, so a
stale reply is dropped automatically.
"""
from __future__ import annotations

import time

import httpx
from loguru import logger

from pipecat.frames.frames import (
    Frame,
    InterruptionFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    UserStartedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.llm_service import LLMService
from pipecat.services.settings import LLMSettings

_FALLBACK = "Sorry, I'm having trouble right now. Please try again, or call the clinic directly."


def _latest_user_text(context) -> str:
    """Pull the most recent user utterance text out of an LLMContext."""
    for msg in reversed(context.get_messages()):
        role = msg.get("role") if isinstance(msg, dict) else getattr(msg, "role", None)
        if role != "user":
            continue
        content = msg.get("content") if isinstance(msg, dict) else getattr(msg, "content", "")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = []
            for p in content:
                if isinstance(p, dict) and p.get("type") == "text":
                    parts.append(p.get("text", ""))
                elif isinstance(p, str):
                    parts.append(p)
            return " ".join(parts).strip()
        return str(content or "").strip()
    return ""


class ClinicLLMService(LLMService):
    def __init__(
        self,
        *,
        clinic_url: str,
        phone_number_id: str,
        caller: str,
        api_key: str = "",
        timeout: float = 15.0,
        **kwargs,
    ) -> None:
        # This "LLM" doesn't call a real model, but the base service validates
        # that all LLM settings are initialized. Set them to None to satisfy it
        # (silences the harmless "LLMSettings: fields NOT_GIVEN" error).
        super().__init__(
            settings=LLMSettings(
                model=None,
                system_instruction=None,
                temperature=None,
                max_tokens=None,
                top_p=None,
                top_k=None,
                frequency_penalty=None,
                presence_penalty=None,
                seed=None,
                filter_incomplete_user_turns=None,
                user_turn_completion_config=None,
            ),
            **kwargs,
        )
        self._url = clinic_url.rstrip("/") + "/whatsapp/call/turn"
        self._api_key = api_key
        self._phone_number_id = phone_number_id
        self._caller = caller
        self._client = httpx.AsyncClient(timeout=timeout)

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)

        if isinstance(frame, InterruptionFrame):
            logger.info("⏹  caller interrupted — bot stops talking")
        elif isinstance(frame, UserStartedSpeakingFrame):
            logger.debug("🎤 caller started speaking")

        if isinstance(frame, LLMContextFrame):
            await self.push_frame(LLMFullResponseStartFrame())
            try:
                text = _latest_user_text(frame.context)
                if text:
                    reply = await self._ask_clinic(text)
                    if reply:
                        logger.info("🔊 speaking reply")
                        await self.push_frame(LLMTextFrame(reply))
                else:
                    logger.warning("⚠️  turn ended but transcript was empty (STT slow / no speech heard)")
            finally:
                await self.push_frame(LLMFullResponseEndFrame())
        else:
            await self.push_frame(frame, direction)

    async def _ask_clinic(self, text: str) -> str:
        # Content only at DEBUG: call transcripts are patient data and don't
        # belong in routine production logs.
        logger.info("📝 caller turn received")
        logger.debug(f"heard: {text!r}")
        headers = {"X-API-Key": self._api_key} if self._api_key else {}
        payload = {
            "phone_number_id": self._phone_number_id,
            "caller": self._caller,
            "text": text,
        }
        t = time.perf_counter()
        try:
            r = await self._client.post(self._url, json=payload, headers=headers)
        except Exception as e:  # network / timeout — never crash the call
            logger.error(f"❌ clinic unreachable: {e}")
            return _FALLBACK
        ms = (time.perf_counter() - t) * 1000
        if r.status_code != 200:
            logger.error(f"❌ clinic HTTP {r.status_code}: {r.text[:200]}")
            return _FALLBACK
        reply = (r.json().get("reply") or "").strip()
        logger.info(f"💬 reply ready ({ms:.0f}ms)")
        logger.debug(f"reply: {reply!r}")
        return reply

    async def cleanup(self) -> None:
        await super().cleanup()
        await self._client.aclose()
