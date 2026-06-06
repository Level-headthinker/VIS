"""Provider registry — selection logic, no network calls."""
import pytest

from app.providers import _select


def test_unknown_provider_raises():
    with pytest.raises(ValueError, match="Unknown TTS provider"):
        _select({"deepgram": lambda: object()}, "nope", "TTS")


def test_known_provider_builds():
    sentinel = object()
    assert _select({"x": lambda: sentinel}, "x", "STT") is sentinel
