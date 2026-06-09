"""REST API-key gate on /voice/* — STT is stubbed so no network is used."""
from fastapi.testclient import TestClient

import app.routers.voice as v
from app.config import settings
from app.main import app
from app.providers.base import Transcript

client = TestClient(app)


def _stub_stt(monkeypatch):
    class FakeSTT:
        async def transcribe(self, audio, *, mime_type, language=None):
            return Transcript(text="hi", language="en", duration_s=1.0)

    monkeypatch.setattr(v, "get_stt", lambda: FakeSTT())


def test_open_when_api_key_blank(monkeypatch):
    monkeypatch.setattr(settings, "API_KEY", "")
    _stub_stt(monkeypatch)
    r = client.post("/voice/transcribe", files={"file": ("a.ogg", b"x", "audio/ogg")})
    assert r.status_code == 200
    assert r.json()["transcript"] == "hi"


def test_rejected_without_key_when_set(monkeypatch):
    monkeypatch.setattr(settings, "API_KEY", "secret123")
    _stub_stt(monkeypatch)
    r = client.post("/voice/transcribe", files={"file": ("a.ogg", b"x", "audio/ogg")})
    assert r.status_code == 401


def test_accepted_with_correct_key(monkeypatch):
    monkeypatch.setattr(settings, "API_KEY", "secret123")
    _stub_stt(monkeypatch)
    r = client.post(
        "/voice/transcribe",
        files={"file": ("a.ogg", b"x", "audio/ogg")},
        headers={"X-API-Key": "secret123"},
    )
    assert r.status_code == 200
