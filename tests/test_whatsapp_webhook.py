"""WhatsApp webhook — verification handshake + payload routing.

No Meta calls are made: with empty META creds the send/download helpers no-op,
so we can exercise routing logic offline.
"""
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
