"""Tiny in-process sliding-window rate limiter.

Good enough to stop one client/sender from draining provider quotas. Like the
session stores, counts are per-process — with multiple workers the effective
limit is ``limit × workers``, which still bounds abuse. (Move to Redis with the
stores if exact global limits ever matter.)
"""
from __future__ import annotations

import threading
import time


class RateLimiter:
    def __init__(self, per_minute: int, window_s: float = 60.0):
        self._limit = per_minute
        self._window = window_s
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Record a hit for `key`; False when it exceeded the per-minute limit."""
        if self._limit <= 0:        # 0 = disabled
            return True
        now = time.time()
        cutoff = now - self._window
        with self._lock:
            recent = [t for t in self._hits.get(key, []) if t > cutoff]
            if len(recent) >= self._limit:
                self._hits[key] = recent
                return False
            recent.append(now)
            self._hits[key] = recent
            # keep the dict from growing forever under many distinct keys
            if len(self._hits) > 10_000:
                self._hits = {
                    k: v for k, v in self._hits.items() if v and v[-1] > cutoff
                }
            return True
