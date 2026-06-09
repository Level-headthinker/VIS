"""Per-sender conversation memory.

WhatsApp has no client to hold history (unlike the browser demo), so the server
keeps it — keyed by sender phone number. This makes voice-note chats coherent
across turns ("book appointment" → "which doctor?" → "the skin one").

This is an **in-memory** store: simple, zero-dependency, perfect for a demo. It
resets on restart and won't share across multiple processes. For production swap
the dict for Redis or a DB table — the interface stays the same.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field


@dataclass
class _Session:
    history: list[dict] = field(default_factory=list)  # [{role, content}, ...]
    updated: float = field(default_factory=time.time)


class SessionStore:
    def __init__(self, ttl_seconds: int = 3600, max_turns: int = 20):
        self._ttl = ttl_seconds
        self._max = max_turns
        self._data: dict[str, _Session] = {}
        self._lock = threading.Lock()

    def history(self, key: str) -> list[dict]:
        with self._lock:
            self._evict_expired()
            s = self._data.get(key)
            return list(s.history) if s else []

    def append(self, key: str, user_text: str, assistant_text: str) -> None:
        with self._lock:
            s = self._data.setdefault(key, _Session())
            s.history.append({"role": "user", "content": user_text})
            s.history.append({"role": "assistant", "content": assistant_text})
            # keep the last N messages (max_turns counts messages, not pairs)
            if len(s.history) > self._max:
                s.history = s.history[-self._max:]
            s.updated = time.time()

    def reset(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def _evict_expired(self) -> None:
        cutoff = time.time() - self._ttl
        stale = [k for k, s in self._data.items() if s.updated < cutoff]
        for k in stale:
            del self._data[k]


class SeenStore:
    """Remembers IDs we've already processed, to drop duplicates.

    Meta redelivers a webhook if it doesn't get a fast 200 (and sometimes just
    retries anyway). Without this, every retry would re-run STT→LLM→TTS and send
    a second reply. We keep IDs for a short TTL — long enough to cover Meta's
    retry window, short enough to stay tiny in memory.
    """

    def __init__(self, ttl_seconds: int = 600):
        self._ttl = ttl_seconds
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def seen(self, key: str) -> bool:
        """Return True if `key` was already recorded; otherwise record it now."""
        if not key:
            return False
        now = time.time()
        with self._lock:
            self._evict(now)
            if key in self._seen:
                return True
            self._seen[key] = now
            return False

    def _evict(self, now: float) -> None:
        cutoff = now - self._ttl
        stale = [k for k, t in self._seen.items() if t < cutoff]
        for k in stale:
            del self._seen[k]
