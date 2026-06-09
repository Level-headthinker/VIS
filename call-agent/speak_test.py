"""Minimal TTS smoke test — no STT, no VAD, no brain.

On connect it just SPEAKS a fixed phrase. Use this to verify the
TTS -> browser-audio path in isolation:

    python speak_test.py
    # open http://localhost:7860/client/ and connect

  • You HEAR the phrase  -> audio output works; the full bot is silent only
                           because mic noise triggers a false interruption that
                           cancels the greeting (use headphones / quiet room).
  • You hear NOTHING     -> the TTS or audio output is the problem (check the
                           console for ElevenLabs/Deepgram errors).

Set the phrase with SPEAK_TEXT in .env (default below). It uses ElevenLabs if
ELEVENLABS_API_KEY is set, otherwise Deepgram.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from dotenv import load_dotenv
from loguru import logger

from pipecat.frames.frames import TTSSpeakFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.runner.types import RunnerArguments
from pipecat.runner.utils import create_transport
from pipecat.services.deepgram.tts import DeepgramTTSService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.transports.base_transport import BaseTransport, TransportParams

# Make .env authoritative: drop stale shell vars first, then load.
for _k in ("TTS_PROVIDER", "ELEVENLABS_VOICE_ID", "ELEVENLABS_MODEL",
           "STT_MODEL", "STT_LANGUAGE", "SPEAK_TEXT", "DEEPGRAM_TTS_VOICE"):
    os.environ.pop(_k, None)
load_dotenv(Path(__file__).with_name(".env"), override=True)

# Default phrase: simple English so you first confirm audio works at all, then
# set SPEAK_TEXT to Urdu once you can hear it.
PHRASE = os.getenv(
    "SPEAK_TEXT",
    # Roman Urdu — speaks on Deepgram (English voice) phonetically, no ElevenLabs needed.
    "Assalam o alaikum! Yeh aik test hai. Agar aap meri awaaz sun rahe hain to audio theek kaam kar raha hai.",
)


def build_tts():
    # Mirrors bot.py: Deepgram by default; ElevenLabs only when TTS_PROVIDER=elevenlabs.
    if os.getenv("TTS_PROVIDER", "deepgram").lower() == "elevenlabs":
        el_key = os.getenv("ELEVENLABS_API_KEY", "")
        if el_key:
            vid = os.getenv("ELEVENLABS_VOICE_ID", "")
            logger.info(f"TTS: ElevenLabs (voice_id={vid})")
            return ElevenLabsTTSService(
                api_key=el_key,
                voice_id=vid,
                model=os.getenv("ELEVENLABS_MODEL", "eleven_flash_v2_5"),
            )
    logger.info("TTS: Deepgram Aura")
    return DeepgramTTSService(
        api_key=os.environ["DEEPGRAM_API_KEY"],
        voice=os.getenv("DEEPGRAM_TTS_VOICE", "aura-2-thalia-en"),
    )


async def run_bot(transport: BaseTransport) -> None:
    tts = build_tts()
    # No STT, no VAD analyzer, no brain -> nothing can interrupt the speech.
    pipeline = Pipeline([transport.input(), tts, transport.output()])
    task = PipelineTask(pipeline, params=PipelineParams(enable_metrics=True))

    @transport.event_handler("on_client_connected")
    async def _on_connected(transport, client):  # noqa: ANN001
        logger.info(f"🔊 connected — speaking: {PHRASE!r}")
        # Say it twice so it's unmistakable.
        await task.queue_frames([TTSSpeakFrame(PHRASE), TTSSpeakFrame(PHRASE)])

    @transport.event_handler("on_client_disconnected")
    async def _on_disconnected(transport, client):  # noqa: ANN001
        logger.info("caller disconnected")
        await task.cancel()

    runner = PipelineRunner(handle_sigint=False)
    await runner.run(task)


async def bot(runner_args: RunnerArguments) -> None:
    # Full debug to a file so the TTS/audio path can be inspected directly.
    logger.add(Path(__file__).with_name("speak.log"), level="DEBUG", mode="w", encoding="utf-8")
    transport = await create_transport(
        runner_args,
        {"webrtc": lambda: TransportParams(audio_in_enabled=True, audio_out_enabled=True)},
    )
    await run_bot(transport)


if __name__ == "__main__":
    from pipecat.runner.run import main

    main()
