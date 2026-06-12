"""Shared API-key dependency for the REST surface.

If ``API_KEY`` is set, protected endpoints require header ``X-API-Key``.
Blank (default) leaves them open so the built-in /demo works. The comparison is
constant-time (``hmac.compare_digest``) so the key can't be guessed
byte-by-byte from response timing.
"""
from __future__ import annotations

import hmac

from fastapi import Header, HTTPException


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Gate the endpoint when API_KEY is configured; no-op when it's blank."""
    from app.config import settings

    if not settings.API_KEY:
        return
    if not x_api_key or not hmac.compare_digest(
        x_api_key.encode(), settings.API_KEY.encode()
    ):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")
