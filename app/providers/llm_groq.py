"""Groq chat-completion LLM.

Thin async wrapper around the same model the clinic-chatbot uses
(``llama-3.1-8b-instant``). The pipeline owns prompt construction; this provider
only turns messages into text.
"""
from __future__ import annotations

from groq import AsyncGroq

from app.config import settings
from app.providers.base import LLMProvider, LLMResult, Message


class GroqLLM(LLMProvider):
    def __init__(self, api_key: str | None = None, model: str | None = None):
        self._client = AsyncGroq(api_key=api_key or settings.GROQ_API_KEY)
        self._model = model or settings.LLM_MODEL

    async def complete(
        self, messages: list[Message], *, max_tokens: int = 300, temperature: float = 0.5
    ) -> LLMResult:
        resp = await self._client.chat.completions.create(
            model=self._model,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            max_tokens=max_tokens,
            temperature=temperature,
        )
        usage = {}
        if resp.usage:
            usage = {
                "prompt_tokens": resp.usage.prompt_tokens,
                "completion_tokens": resp.usage.completion_tokens,
                "total_tokens": resp.usage.total_tokens,
            }
        return LLMResult(
            text=(resp.choices[0].message.content or "").strip(),
            model=self._model,
            usage=usage,
        )
