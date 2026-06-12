"""VIS Call Agent — a self-hosted Pipecat voice agent for WhatsApp Calling.

Pipeline (canonical Pipecat 1.3 shape — this is what makes it feel natural):

    transport.input() → stt → user_aggregator(VAD) → ClinicLLMService → tts
        → transport.output() → assistant_aggregator

Why the aggregators matter: VAD on the *user aggregator* is what detects the end
of a caller's turn (so one sentence = one reply, not several) and what enables
**barge-in** — the caller can interrupt the bot mid-sentence and it stops talking
and listens. (VAD does NOT belong on TransportParams in 1.3 — it's ignored there.)

The "LLM" is ClinicLLMService: each completed turn is POSTed to the clinic
/whatsapp/call/turn endpoint, so live calls book through the SAME brain
(handle_turn) as web chat, WhatsApp text and voice notes.

Run it two ways (same code, different transport):
  • Browser test:    python bot.py   → open the printed localhost URL and talk
  • WhatsApp calls:  set WHATSAPP_* env, point Meta's `calls` webhook here

NOTE: Pipecat's API moves fast; this targets 1.3.x. Pin after first install.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# Windows: force UTF-8 on stdout/stderr so emoji in logs (e.g. Pipecat's
# "Bot ready!" banner) don't crash with a cp1252 UnicodeEncodeError when output
# is redirected to a file, a service, or a Docker container. Must run before the
# pipecat import below (which logs a banner).
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import httpx
from dotenv import load_dotenv
from loguru import logger

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import TTSSpeakFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.runner.types import RunnerArguments
from pipecat.runner.utils import create_transport
from pipecat.services.deepgram.stt import DeepgramSTTService
from pipecat.services.deepgram.tts import DeepgramTTSService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.transports.base_transport import BaseTransport, TransportParams

from brain import ClinicLLMService

# Local dev: when a .env file exists next to this script, make it the SINGLE
# source of truth — drop any stale shell-session vars first (a leftover
# $env:TTS_PROVIDER / ELEVENLABS_VOICE_ID was silently flipping the voice to
# Deepgram/robotic), then load it. In containers (no .env file; config arrives
# as real environment variables) we must NOT pop anything.
_ENV_FILE = Path(__file__).with_name(".env")
if _ENV_FILE.exists():
    for _k in ("TTS_PROVIDER", "ELEVENLABS_VOICE_ID", "ELEVENLABS_MODEL",
               "STT_MODEL", "STT_LANGUAGE", "GREETING", "DEEPGRAM_TTS_VOICE"):
        os.environ.pop(_k, None)
    load_dotenv(_ENV_FILE, override=True)

CLINIC_URL = os.getenv("CLINIC_API_URL", "http://localhost:8000")
CLINIC_API_KEY = os.getenv("CLINIC_API_KEY", "")          # must match clinic VIS_API_KEY
PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
TEST_CALLER = os.getenv("TEST_CALLER", "923000000000")    # browser-test identity
GREETING = os.getenv(
    "GREETING",
    # Roman Urdu (Sarah pronounces it more cleanly than Urdu script).
    "Assalam o alaikum! Call karne ka shukria. Main aap ki kya madad kar sakti hoon?",
)


_LOGGING_DONE = False


def _setup_logging():
    """Clean, readable logs: hide Pipecat's DEBUG spam (ICE candidates, frame
    links) and show the conversation lifecycle. Set LOG_LEVEL=DEBUG to see all.

    Runs once per process — ``bot()`` is invoked for EVERY connection, and
    re-adding sinks each call would truncate call.log mid-session and duplicate
    console lines.
    """
    global _LOGGING_DONE
    if _LOGGING_DONE:
        return
    _LOGGING_DONE = True
    logger.remove()
    logger.add(
        sys.stderr,
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <7}</level> | <level>{message}</level>",
    )
    # Also write a clean log file (fresh each process run) for inspection.
    logger.add(
        Path(__file__).with_name("call.log"),
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="{time:HH:mm:ss} | {level: <7} | {message}",
        mode="w",
        encoding="utf-8",
    )


def _require_env(name: str) -> str:
    """A clear startup error beats a KeyError traceback mid-call."""
    value = os.getenv(name, "")
    if not value:
        raise SystemExit(
            f"{name} is not set — add it to call-agent/.env (or the container env)."
        )
    return value


_el_key_ok: bool | None = None   # checked once per process, not per call


async def _elevenlabs_key_ok(key: str) -> bool:
    """Verify the key can actually do Text-to-Speech (a tiny synth). Catches dead
    keys, missing TTS permission, exhausted quota, and account blocks (e.g. free
    tier disabled for VPN use) so we fall back to Deepgram instead of going silent."""
    global _el_key_ok
    if _el_key_ok is not None:
        return _el_key_ok
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                "https://api.elevenlabs.io/v1/text-to-speech/EXAVITQu4vr4xnSDxMaL",
                headers={"xi-api-key": key, "Content-Type": "application/json"},
                json={"text": ".", "model_id": "eleven_flash_v2_5"},
            )
            resp.raise_for_status()
        _el_key_ok = True
    except Exception as e:  # noqa: BLE001
        logger.warning(f"ElevenLabs TTS unavailable ({e}) — using Deepgram instead")
        _el_key_ok = False
    return _el_key_ok


async def build_tts():
    """ElevenLabs Sarah (natural) when the key is VALID; otherwise Deepgram, so the
    bot is never silent. This avoids the 'writes but no audio' failure caused by an
    expired/invalid ElevenLabs key (HTTP 401)."""
    el_key = os.getenv("ELEVENLABS_API_KEY", "")
    if el_key and await _elevenlabs_key_ok(el_key):
        speed = float(os.getenv("TTS_SPEED", "0.9"))  # <1.0 = slower; range ~0.7–1.2
        logger.info(f"TTS: ElevenLabs Sarah (EXAVITQu4vr4xnSDxMaL) [speed={speed}]")
        return ElevenLabsTTSService(
            api_key=el_key,
            voice_id="EXAVITQu4vr4xnSDxMaL",      # Sarah, premade — natural, works on any plan
            model="eleven_flash_v2_5",
            params=ElevenLabsTTSService.InputParams(speed=speed),
        )
    logger.warning("TTS: Deepgram Aura — robotic but AUDIBLE (fix ELEVENLABS_API_KEY for natural voice)")
    return DeepgramTTSService(
        api_key=_require_env("DEEPGRAM_API_KEY"),
        voice="aura-2-thalia-en",
    )


async def run_bot(transport: BaseTransport, runner_args: RunnerArguments, caller: str) -> None:
    stt = DeepgramSTTService(
        api_key=_require_env("DEEPGRAM_API_KEY"),
        settings=DeepgramSTTService.Settings(
            # nova-2 connects reliably (nova-3 was returning 405 on this account).
            model="nova-2-general",
            language="multi",
            punctuate=True,
            interim_results=True,     # snappier; the aggregator waits for VAD turn-end
        ),
    )

    tts = await build_tts()

    # The "LLM" is the clinic brain.
    llm = ClinicLLMService(
        clinic_url=CLINIC_URL,
        phone_number_id=PHONE_NUMBER_ID,
        caller=caller,
        api_key=CLINIC_API_KEY,
    )

    # VAD on the user aggregator = turn-taking + barge-in. Defaults are tuned
    # LESS sensitive than Pipecat's (0.7/0.2/0.2/0.6) so background noise / mic
    # echo doesn't fire false "user started speaking" that cancels the greeting
    # and replies. Override via env if needed.
    vad = SileroVADAnalyzer(
        params=VADParams(
            confidence=float(os.getenv("VAD_CONFIDENCE", "0.85")),  # need clearer speech
            start_secs=float(os.getenv("VAD_START_SECS", "0.3")),   # sustained, not a blip
            stop_secs=float(os.getenv("VAD_STOP_SECS", "0.8")),     # don't end turn too fast
            min_volume=float(os.getenv("VAD_MIN_VOLUME", "0.75")),  # ignore quiet noise
        )
    )
    context = LLMContext()
    user_aggregator, assistant_aggregator = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(vad_analyzer=vad),
    )

    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            user_aggregator,
            llm,
            tts,
            transport.output(),
            assistant_aggregator,
        ]
    )

    task = PipelineTask(
        pipeline,
        params=PipelineParams(enable_metrics=True, enable_usage_metrics=True),
    )

    @transport.event_handler("on_client_connected")
    async def _on_connected(transport, client):  # noqa: ANN001
        logger.info("📞 ── caller connected ──")
        logger.info(f"🗣️  greeting (Urdu): {GREETING}")
        # Speak a fixed greeting directly (no brain call needed for hello).
        await task.queue_frames([TTSSpeakFrame(GREETING)])

    @transport.event_handler("on_client_disconnected")
    async def _on_disconnected(transport, client):  # noqa: ANN001
        logger.info("caller disconnected")
        await task.cancel()

    runner = PipelineRunner(handle_sigint=runner_args.handle_sigint)
    await runner.run(task)


async def bot(runner_args: RunnerArguments) -> None:
    """Entrypoint the Pipecat runner calls for each new connection/call."""
    _setup_logging()
    transport_params = {
        "webrtc": lambda: TransportParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
        ),
    }
    transport = await create_transport(runner_args, transport_params)
    # Real WhatsApp calls carry the caller's number in metadata; until that's
    # wired, browser tests use TEST_CALLER. See README "WhatsApp caller id".
    caller = getattr(runner_args, "caller", None) or TEST_CALLER
    await run_bot(transport, runner_args, caller)


if __name__ == "__main__":
    from pipecat.runner.run import main

    main()
