"""Language detection + per-language reply locks.

Ported from clinic-chatbot's ``services/llm.py`` so voice replies follow the same
English / Roman-Urdu / Urdu-script rules the text bot already uses. Kept here as a
standalone module (no Groq import) so it can be reused and unit-tested cheaply.

Returned codes: ``"en"`` | ``"ur-roman"`` | ``"ur"``.
"""
from __future__ import annotations

_URDU_CHARS = set("ابپتثجچحخدذرزژسشصضطظعغفقکگلمنوہھءیے")

# Strong signals — a single word confirms Roman Urdu (never used in English).
_ROMAN_URDU_STRONG = {
    "mujhe", "mjhe", "chahiye", "bukhar", "bimaar",
    "takleef", "dard", "theek", "zaroor", "bilkul",
    "apka", "apki", "mera", "meri", "milna", "kahan",
    "waqt", "shukriya", "meherbani",
}

# Weak signals — common in both languages; need 2+ to confirm.
_ROMAN_URDU_WEAK = {
    "kya", "naam", "hai", "hain", "nahi", "nai", "aur",
    "phir", "lekin", "kyun", "kyunke", "kaise",
    "ji", "jee", "haan", "han", "kal", "aaj", "abhi",
}


def detect_language(message: str) -> str:
    if any(ch in _URDU_CHARS for ch in message):
        return "ur"

    cleaned = message.strip()
    if not any(c.isalpha() for c in cleaned):
        return "en"

    words = set(cleaned.lower().split())
    if words & _ROMAN_URDU_STRONG:
        return "ur-roman"
    if len(words & _ROMAN_URDU_WEAK) >= 2:
        return "ur-roman"
    return "en"


# Whisper language hints (ISO-639-1). Roman Urdu audio is still Urdu speech, so
# we hint "ur" for both Urdu variants; "" lets Whisper auto-detect.
WHISPER_HINT = {"en": "en", "ur": "ur", "ur-roman": "ur"}

# Final, authoritative instruction appended just before the LLM replies.
# (Small models ignore buried rules — placement matters, same as clinic-chatbot.)
LANGUAGE_LOCK = {
    "en": (
        "FINAL RULE: The user spoke in ENGLISH. Reply entirely in English. "
        "No Urdu words."
    ),
    "ur-roman": (
        "FINAL RULE: The user spoke in Roman Urdu (Pakistani). Reply entirely in "
        "Roman Urdu using Pakistani vocabulary (aap, theek hai, zaroor, shukriya). "
        "No Hindi-only words, no Urdu script, no English sentences."
    ),
    "ur": (
        "FINAL RULE: The user spoke in Urdu. Reply entirely in Urdu script using "
        "Pakistani Urdu. No Roman Urdu, no Hindi, no English."
    ),
}
