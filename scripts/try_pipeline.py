"""Quick local smoke test — run the full pipeline on an audio file, no server.

Usage:
    python -m scripts.try_pipeline path\\to\\voice.ogg
    python -m scripts.try_pipeline path\\to\\voice.ogg --no-audio
    python -m scripts.try_pipeline path\\to\\voice.ogg --prompt "You are a clinic receptionist."

Writes the spoken reply to out/reply.mp3 (unless --no-audio).
"""
from __future__ import annotations

import argparse
import asyncio
import mimetypes
import pathlib

from app.core.pipeline import VoiceRequest, run_pipeline


async def main(args):
    path = pathlib.Path(args.file)
    if not path.exists():
        raise SystemExit(f"File not found: {path}")

    mime = mimetypes.guess_type(path.name)[0] or "audio/ogg"
    req = VoiceRequest(
        audio=path.read_bytes(),
        mime_type=mime,
        system_prompt=args.prompt,
        want_audio=not args.no_audio,
    )
    result = await run_pipeline(req)

    print("\n── transcript ──")
    print(result.transcript or "(empty)")
    print(f"\nlanguage: {result.language}")
    print("\n── reply ──")
    print(result.reply_text or "(empty)")
    print("\ntimings (ms):", result.timings_ms)
    print("usage:", result.usage)

    if result.audio:
        out = pathlib.Path("out") / "reply.mp3"
        out.parent.mkdir(exist_ok=True)
        out.write_bytes(result.audio)
        print(f"\nspoken reply → {out}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("file", help="audio file (ogg/mp3/wav/m4a)")
    p.add_argument("--prompt", default="", help="system persona")
    p.add_argument("--no-audio", action="store_true", help="skip TTS")
    asyncio.run(main(p.parse_args()))
