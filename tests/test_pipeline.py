"""Pipeline message assembly — pure logic, no API keys needed."""
from app.config import settings
from app.core.language import LANGUAGE_LOCK
from app.core.pipeline import _build_messages


def test_skips_malformed_history_items():
    history = [
        {"role": "user", "content": "hi"},
        {"role": "assistant"},            # missing content
        {"content": "orphan"},            # missing role
        {"role": "user", "content": ""},  # empty content
        {"role": "assistant", "content": "hello"},
    ]
    msgs = _build_messages("", history, "next", "en")
    contents = [m.content for m in msgs]
    assert "hi" in contents and "hello" in contents
    assert "orphan" not in contents
    assert msgs[0].role == "system"           # persona first
    assert msgs[-1].role == "user" and msgs[-1].content == "next"


def test_caps_history_to_setting(monkeypatch):
    monkeypatch.setattr(settings, "MAX_HISTORY_MESSAGES", 2)
    history = [{"role": "user", "content": f"m{i}"} for i in range(10)]
    msgs = _build_messages("", history, "q", "en")
    carried = [m.content for m in msgs if m.content.startswith("m")]
    assert carried == ["m8", "m9"]            # only the last 2 survive


def test_unknown_language_falls_back_to_english_lock():
    msgs = _build_messages("", [], "hi", "fr")
    assert any(m.content == LANGUAGE_LOCK["en"] for m in msgs)
