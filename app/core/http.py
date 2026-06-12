"""Shared async HTTP client + retry helper.

One ``httpx.AsyncClient`` per process means connection/TLS reuse across every
Meta and TTS call instead of a fresh handshake per request — a real latency win
in a voice pipeline. Closed from the FastAPI lifespan on shutdown.
"""
from __future__ import annotations

import asyncio
import logging

import httpx

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}

_client: httpx.AsyncClient | None = None


def get_http_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
    return _client


async def close_http_client() -> None:
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


async def post_with_retry(
    url: str, *, retries: int = 2, backoff_s: float = 0.5, **kwargs
) -> httpx.Response:
    """POST with small backoff on transient failures (429/5xx/transport).

    Providers (Deepgram, ElevenLabs, Meta) all rate-limit transiently; one
    retry usually turns a dropped reply into a delivered one.
    """
    client = get_http_client()
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = await client.post(url, **kwargs)
        except httpx.TransportError as e:
            last_exc = e
            if attempt == retries:
                raise
            logger.warning("POST %s transport error (%s), retrying", url, e)
        else:
            if resp.status_code in _RETRYABLE_STATUS and attempt < retries:
                logger.warning(
                    "POST %s returned %s, retrying", url, resp.status_code
                )
            else:
                return resp
        await asyncio.sleep(backoff_s * (attempt + 1))
    raise last_exc or RuntimeError("unreachable")
