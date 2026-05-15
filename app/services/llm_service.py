"""
LLM Service — wraps the Google Gemini 2.5 Flash client with retry logic.

Requirements: 2.6, 5.6, 7.5, 9.7
"""

from __future__ import annotations

import asyncio
import logging

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import get_settings

logger = logging.getLogger(__name__)

MODEL = "gemini-2.5-flash"

# Gemini 2.5 Flash uses thinking tokens internally.
# We disable thinking for short/fast calls to avoid MAX_TOKENS on small budgets.
# Callers that need reasoning can pass a higher max_tokens value.
_THINKING_BUDGET = 0  # 0 = disable thinking (fastest, cheapest)


class LLMServiceError(Exception):
    """Raised when all retry attempts to the LLM are exhausted."""


def _get_client() -> genai.Client:
    settings = get_settings()
    return genai.Client(api_key=settings.GEMINI_API_KEY)


def _extract_text(response) -> str:
    """
    Safely extract text from a Gemini response.
    Handles cases where response.text is None (e.g. thinking mode, MAX_TOKENS).
    """
    # Fast path — SDK already assembled the text
    if response.text is not None:
        return response.text

    # Fallback — walk the parts manually
    if response.candidates:
        for candidate in response.candidates:
            if candidate.content and candidate.content.parts:
                texts = [p.text for p in candidate.content.parts if p.text]
                if texts:
                    return "".join(texts)
            # Log finish reason to help diagnose truncation
            if candidate.finish_reason:
                logger.warning("Gemini finish_reason: %s", candidate.finish_reason)

    raise LLMServiceError("Gemini returned an empty response (no text in any part)")


@retry(
    retry=retry_if_exception_type((
        genai_errors.ServerError,
        genai_errors.APIError,
    )),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    reraise=False,
)
async def _attempt_complete(prompt: str, system: str, max_tokens: int) -> str:
    """Single attempt — tenacity retries this on transient errors."""
    client = _get_client()
    loop = asyncio.get_event_loop()

    def _call() -> str:
        config = types.GenerateContentConfig(
            system_instruction=system if system else None,
            max_output_tokens=max_tokens,
            temperature=0.7,
            thinking_config=types.ThinkingConfig(
                thinking_budget=_THINKING_BUDGET,
            ),
        )
        response = client.models.generate_content(
            model=MODEL,
            contents=prompt,
            config=config,
        )
        return _extract_text(response)

    return await loop.run_in_executor(None, _call)


async def complete(prompt: str, system: str = "", max_tokens: int = 1024) -> str:
    """
    Call Gemini 2.5 Flash and return the text response.

    Retries up to 3 times with exponential backoff on transient errors.
    Raises LLMServiceError when all retries are exhausted.
    """
    try:
        return await _attempt_complete(prompt=prompt, system=system, max_tokens=max_tokens)
    except Exception as exc:
        logger.error("LLM call failed after retries: %s", exc)
        raise LLMServiceError(str(exc)) from exc
