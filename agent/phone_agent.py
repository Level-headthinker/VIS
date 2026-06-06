"""Real-time voice agent for phone calls (LiveKit Agents).

This is a SEPARATE path from the WhatsApp pipeline:

  WhatsApp  = async   (file in → file out, batch Whisper)   → app/
  Phone     = realtime (continuous audio, streaming)         → this file

It still uses the same vendors/accounts (Deepgram + Groq), just the *streaming*
versions: Deepgram Nova for live STT, Deepgram Aura for live TTS, Groq (via its
OpenAI-compatible endpoint) for the LLM, and Silero VAD for turn-taking.

Run it as a worker (it waits for sessions, like a web server waits for requests):

    python -m agent.phone_agent dev        # dev mode, hot-reload
    python -m agent.phone_agent console     # talk to it in your terminal
    python -m agent.phone_agent start       # production

Then connect a browser/phone to the same LiveKit room (see LIVEKIT_SETUP.md).
Needs LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET in .env.
"""
from __future__ import annotations

import logging

from dotenv import load_dotenv
from livekit.agents import (
    Agent,
    AgentSession,
    JobContext,
    JobProcess,
    WorkerOptions,
    cli,
)
from livekit.plugins import deepgram, openai, silero

from app.config import settings

load_dotenv()
logger = logging.getLogger("vis-phone-agent")

# Groq is OpenAI-compatible — point the OpenAI plugin at its endpoint.
_GROQ_BASE = "https://api.groq.com/openai/v1"

# Spoken-conversation persona. Short replies, no markdown — it's read aloud.
_PHONE_PROMPT = (
    (settings.WHATSAPP_SYSTEM_PROMPT or settings.DEFAULT_SYSTEM_PROMPT)
    + "\n\nThis is a live phone call. Keep replies short (1–2 sentences), "
    "speak plainly with no markdown or lists, and reply in the caller's language "
    "(English / Urdu)."
)


def prewarm(proc: JobProcess) -> None:
    """Load the VAD model once per worker process (it's reused across calls)."""
    proc.userdata["vad"] = silero.VAD.load()


async def entrypoint(ctx: JobContext) -> None:
    await ctx.connect()

    session = AgentSession(
        # Streaming STT — Nova-3, multilingual so it follows Urdu/English mid-call.
        # endpointing_ms = silence before STT finalizes a phrase (lower = snappier,
        # but too low clips pauses — 250ms is a safe-but-quick balance).
        stt=deepgram.STT(model="nova-3", language="multi", endpointing_ms=250),
        # LLM — same Groq model as the rest of VIS, via OpenAI-compatible API.
        llm=openai.LLM(
            model=settings.LLM_MODEL,
            base_url=_GROQ_BASE,
            api_key=settings.GROQ_API_KEY,
        ),
        # Streaming TTS — Deepgram Aura (English voice; swap for Urdu later).
        tts=deepgram.TTS(model=settings.TTS_MODEL),
        vad=ctx.proc.userdata["vad"],
        # ── Latency tuning ──────────────────────────────────────────
        # How long to wait after you stop talking before the agent replies.
        # Defaults are ~0.5s/6s; tightening these makes turns feel snappier.
        min_endpointing_delay=0.3,
        max_endpointing_delay=3.0,
        # Start drafting the reply before the turn is fully committed, then
        # finalize — shaves perceived latency off every turn.
        preemptive_generation=True,
    )

    await session.start(agent=Agent(instructions=_PHONE_PROMPT), room=ctx.room)

    # Speak first so the caller isn't greeted by silence.
    await session.generate_reply(
        instructions="Greet the caller warmly in English and ask how you can help."
    )


if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, prewarm_fnc=prewarm))
