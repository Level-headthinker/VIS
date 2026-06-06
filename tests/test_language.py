"""Language detection — pure logic, no API keys needed."""
from app.core.language import LANGUAGE_LOCK, detect_language


def test_english():
    assert detect_language("hello, I want to book an appointment") == "en"
    assert detect_language("yes") == "en"
    assert detect_language("12345") == "en"          # digits → default en


def test_roman_urdu_strong():
    assert detect_language("mujhe doctor se milna hai") == "ur-roman"
    assert detect_language("bukhar hai") == "ur-roman"


def test_roman_urdu_weak_needs_two():
    assert detect_language("kya hai") == "ur-roman"   # two weak signals
    assert detect_language("hai") == "en"             # single weak → not enough


def test_urdu_script():
    assert detect_language("سینے میں درد ہے") == "ur"


def test_every_language_has_a_lock():
    for code in ("en", "ur-roman", "ur"):
        assert code in LANGUAGE_LOCK and LANGUAGE_LOCK[code]
