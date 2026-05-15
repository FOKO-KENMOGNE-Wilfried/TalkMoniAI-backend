"""
LLM Service — wraps the Anthropic Claude client with retry logic.

Requirements: 2.6, 5.6, 7.5, 9.7
"""

from __future__ import annotations

import logging

import anthropic
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import get_settings

logger = logging.getLogger(__name__)


class LLMServiceError(Exception):
    """Raised when all retry attempts to the LLM are exhausted."""


def _get_client() -> anthropic.Anthropic:
    settings = get_settings()
    return anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)


@retry(
    retry=retry_if_exception_type((anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError)),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    reraise=False,
)
async def _attempt_complete(prompt: str, system: str, max_tokens: int) -> str:
    """Single attempt — tenacity retries this on transient errors."""
    client = _get_client()
    # Anthropic SDK is synchronous; run in thread to avoid blocking event loop
    import asyncio
    loop = asyncio.get_event_loop()

    def _call():
        return client.messages.create(
            model="claude-sonnet-4-5",
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )

    response = await loop.run_in_executor(None, _call)
    return response.content[0].text


async def complete(prompt: str, system: str = "", max_tokens: int = 1024) -> str:
    """
    Call the LLM and return the text response.

    Retries up to 3 times with exponential backoff on transient errors.
    Raises LLMServiceError when all retries are exhausted.
    """
    try:
        return await _attempt_complete(prompt=prompt, system=system, max_tokens=max_tokens)
    except Exception as exc:
        logger.error("LLM call failed after retries: %s", exc)
        raise LLMServiceError(str(exc)) from exc
