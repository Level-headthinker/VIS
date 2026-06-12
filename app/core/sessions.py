"""Per-sender conversation memory.

WhatsApp has no client to hold history (unlike the browser demo), so the server
keeps it — keyed by sender phone number. This makes voice-note chats coherent
across turns ("book appointment" → "which doctor?" → "the skin one").

Two backends, picked by config (see ``make_stores``):

* **In-memory** (default): zero-dependency, resets on restart, single-process
  only — right for dev and single-worker deploys.
* **Redis** (``REDIS_URL`` set): shared across workers/replicas, survives
  restarts. Required before running uvicorn with ``--workers > 1`` or scaling
  to multiple containers — otherwise message de-dup breaks (double replies on
  Meta retries) and conversation memory fragments.

Redis methods are async; the WhatsApp router calls both backends through a
small awaitable-aware shim, so the in-memory API (and its tests) stay sync.
"""
from __future__ import annotations

import json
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


# ── Redis backends (multi-worker / multi-replica) ────────────────────────────

class RedisSessionStore:
    """Same shape as SessionStore but async, backed by a Redis list per sender."""

    def __init__(self, url: str, ttl_seconds: int = 3600, max_turns: int = 20):
        import redis.asyncio as redis  # lazy: only needed when REDIS_URL is set

        self._r = redis.from_url(url, decode_responses=True)
        self._ttl = ttl_seconds
        self._max = max_turns

    @staticmethod
    def _key(key: str) -> str:
        return f"vis:session:{key}"

    async def history(self, key: str) -> list[dict]:
        items = await self._r.lrange(self._key(key), 0, -1)
        return [json.loads(x) for x in items]

    async def append(self, key: str, user_text: str, assistant_text: str) -> None:
        k = self._key(key)
        async with self._r.pipeline(transaction=True) as pipe:
            pipe.rpush(
                k,
                json.dumps({"role": "user", "content": user_text}),
                json.dumps({"role": "assistant", "content": assistant_text}),
            )
            pipe.ltrim(k, -self._max, -1)
            pipe.expire(k, self._ttl)
            await pipe.execute()

    async def reset(self, key: str) -> None:
        await self._r.delete(self._key(key))


class RedisSeenStore:
    """Atomic message-id de-dup via SET NX — correct across workers."""

    def __init__(self, url: str, ttl_seconds: int = 600):
        import redis.asyncio as redis

        self._r = redis.from_url(url, decode_responses=True)
        self._ttl = ttl_seconds

    async def seen(self, key: str) -> bool:
        if not key:
            return False
        # SET NX returns True only for the first writer — the atomic version
        # of "check then record", safe when two workers race on a Meta retry.
        was_set = await self._r.set(f"vis:seen:{key}", "1", nx=True, ex=self._ttl)
        return not was_set


def make_stores(settings) -> tuple[object, object]:
    """Build (sessions, seen) from config: Redis when REDIS_URL is set."""
    if settings.REDIS_URL:
        return (
            RedisSessionStore(
                settings.REDIS_URL, ttl_seconds=settings.SESSION_TTL_SECONDS
            ),
            RedisSeenStore(settings.REDIS_URL),
        )
    return (
        SessionStore(ttl_seconds=settings.SESSION_TTL_SECONDS),
        SeenStore(),
    )
