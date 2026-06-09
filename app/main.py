"""VIS application entrypoint.

Run locally:
    uvicorn app.main:app --reload --port 8080

Then open http://127.0.0.1:8080/docs for an interactive console.
"""
import logging
import pathlib

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app import __version__
from app.config import settings
from app.routers import health, voice, whatsapp

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)

_STATIC = pathlib.Path(__file__).parent / "static"

app = FastAPI(
    title="VIS — Voice Intelligence Service",
    version=__version__,
    description="Provider-agnostic voice pipeline (STT → LLM → TTS) as a service.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(voice.router)
app.include_router(whatsapp.router)


@app.get("/demo", include_in_schema=False)
def demo():
    """Browser mic demo — press and hold to talk, hear the reply spoken back."""
    return FileResponse(_STATIC / "index.html")
