"""WhatsApp webhook — verification handshake + payload routing.

No Meta calls are made: with empty META creds the send/download helpers no-op,
so we can exercise routing logic offline.
"""
import hashlib
import hmac
import json

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app

client = TestClient(app)


def test_verify_handshake_ok():
    r = client.get(
        "/whatsapp/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": settings.META_VERIFY_TOKEN,   # whatever is configured
            "hub.challenge": "12345",
        },
    )
    assert r.status_code == 200
    assert r.text == "12345"


def test_verify_handshake_bad_token():
    r = client.get(
        "/whatsapp/webhook",
        params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "x"},
    )
    assert r.status_code == 403


def test_text_message_is_handled(monkeypatch):
    # Stub the LLM so the test stays offline; verify text routes to run_text +
    # the reply is stored in the sender's session.
    import app.routers.whatsapp as wa

    async def fake_run_text(text, *, system_prompt="", history=None):
        return f"echo:{text}", "en"

    monkeypatch.setattr(wa, "run_text", fake_run_text)
    wa._sessions.reset("92300")

    payload = {
        "entry": [{"changes": [{"value": {"messages": [
            {"from": "92300", "type": "text", "text": {"body": "hello"}}
        ]}}]}]
    }
    r = client.post("/whatsapp/webhook", json=payload)
    assert r.status_code == 200
    # The exchange is remembered for the next turn.
    assert wa._sessions.history("92300") == [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "echo:hello"},
    ]


def test_unsupported_type_is_ignored():
    payload = {
        "entry": [{"changes": [{"value": {"messages": [
            {"from": "92300", "type": "image", "image": {"id": "x"}}
        ]}}]}]
    }
    r = client.post("/whatsapp/webhook", json=payload)
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_duplicate_message_id_processed_once(monkeypatch):
    """A Meta retry (same message id) must not trigger a second reply."""
    import app.routers.whatsapp as wa

    calls = []

    async def fake_run_text(text, *, system_prompt="", history=None):
        calls.append(text)
        return f"echo:{text}", "en"

    monkeypatch.setattr(wa, "run_text", fake_run_text)
    wa._sessions.reset("92dup")

    payload = {
        "entry": [{"changes": [{"value": {"messages": [
            {"id": "MSG-DUP-1", "from": "92dup", "type": "text", "text": {"body": "hi"}}
        ]}}]}]
    }
    assert client.post("/whatsapp/webhook", json=payload).status_code == 200
    assert client.post("/whatsapp/webhook", json=payload).status_code == 200  # retry
    assert calls == ["hi"]   # handled exactly once


# ── Signature verification (only enforced when META_APP_SECRET is set) ────────

def test_invalid_json_body_is_rejected():
    r = client.post(
        "/whatsapp/webhook",
        content=b"not json",
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 400


def test_signature_rejected_when_secret_set(monkeypatch):
    monkeypatch.setattr(settings, "META_APP_SECRET", "topsecret")
    raw = json.dumps({"entry": []}).encode()
    r = client.post(
        "/whatsapp/webhook",
        content=raw,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=bad"},
    )
    assert r.status_code == 403


def test_signature_accepted_when_valid(monkeypatch):
    monkeypatch.setattr(settings, "META_APP_SECRET", "topsecret")
    raw = json.dumps({"entry": []}).encode()
    sig = "sha256=" + hmac.new(b"topsecret", raw, hashlib.sha256).hexdigest()
    r = client.post(
        "/whatsapp/webhook",
        content=raw,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig},
    )
    assert r.status_code == 200
