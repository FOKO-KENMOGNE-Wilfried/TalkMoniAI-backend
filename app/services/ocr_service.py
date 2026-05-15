"""
OCR Service — extracts Mobile Money fields from images.

Supports two engines selected via OCR_ENGINE env var:
  - "tesseract": uses pytesseract (local, free)
  - "gpt-vision": uses OpenAI GPT-4 Vision (requires OPENAI_API_KEY)

Requirements: 3.2, 3.3, 3.7
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

REQUIRED_FIELDS = [
    "transaction_amount",
    "transaction_date",
    "sender_id",
    "receiver_id",
    "transaction_type",
]


class OCRServiceError(Exception):
    """Raised when the OCR engine fails or times out."""


@dataclass
class OCRResult:
    """Structured result from OCR extraction."""
    transaction_amount: float | None = None
    transaction_date: str | None = None
    sender_id: str | None = None
    receiver_id: str | None = None
    transaction_type: str | None = None
    confidence_scores: dict[str, float] = field(default_factory=dict)

    def low_confidence_fields(self, threshold: float = 0.6) -> list[tuple[str, Any, float]]:
        """Return list of (field_name, value, confidence) for fields below threshold."""
        result = []
        for fname in REQUIRED_FIELDS:
            conf = self.confidence_scores.get(fname, 0.0)
            if conf < threshold:
                result.append((fname, getattr(self, fname), conf))
        return result


async def extract_momo_fields(image_bytes: bytes, mime_type: str) -> dict:
    """
    Extract Mobile Money fields from an image.

    Dispatches to the engine selected by OCR_ENGINE env var.
    Raises OCRServiceError on engine failure or 30s timeout.

    Returns a dict with:
      - "fields": dict of extracted field values
      - "low_confidence_fields": list of (field_name, value, confidence) tuples
      - "confidence_scores": dict of per-field confidence floats
    """
    from app.config import get_settings
    settings = get_settings()
    engine = settings.OCR_ENGINE

    try:
        if engine == "tesseract":
            coro = _extract_with_tesseract(image_bytes)
        else:
            coro = _extract_with_gpt_vision(image_bytes, mime_type)

        result: OCRResult = await asyncio.wait_for(coro, timeout=30.0)
    except asyncio.TimeoutError:
        logger.error("OCR engine '%s' timed out after 30s", engine)
        raise OCRServiceError(f"OCR engine '{engine}' timed out after 30 seconds")
    except OCRServiceError:
        raise
    except Exception as exc:
        logger.error("OCR engine '%s' raised an exception: %s", engine, exc)
        raise OCRServiceError(str(exc)) from exc

    return {
        "fields": {
            "transaction_amount": result.transaction_amount,
            "transaction_date": result.transaction_date,
            "sender_id": result.sender_id,
            "receiver_id": result.receiver_id,
            "transaction_type": result.transaction_type,
        },
        "low_confidence_fields": result.low_confidence_fields(),
        "confidence_scores": result.confidence_scores,
    }


async def _extract_with_tesseract(image_bytes: bytes) -> OCRResult:
    """Extract fields using pytesseract (runs in thread pool to avoid blocking)."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _tesseract_sync, image_bytes)


def _tesseract_sync(image_bytes: bytes) -> OCRResult:
    """Synchronous Tesseract extraction — called from thread pool."""
    try:
        import pytesseract
        from PIL import Image
    except ImportError as exc:
        raise OCRServiceError(f"pytesseract or Pillow not installed: {exc}") from exc

    image = Image.open(io.BytesIO(image_bytes))
    raw_text = pytesseract.image_to_string(image, lang="fra+eng")

    return _parse_momo_text(raw_text)


def _parse_momo_text(text: str) -> OCRResult:
    """
    Heuristic parser for Mobile Money receipt text.
    Assigns confidence scores based on regex match quality.
    """
    result = OCRResult()
    confidence: dict[str, float] = {}

    # Transaction amount — look for XAF amounts like "5 000 XAF" or "5000 FCFA"
    amount_match = re.search(
        r"(\d[\d\s]*(?:\.\d+)?)\s*(?:XAF|FCFA|F\s*CFA)", text, re.IGNORECASE
    )
    if amount_match:
        raw = amount_match.group(1).replace(" ", "")
        try:
            result.transaction_amount = float(raw)
            confidence["transaction_amount"] = 0.8
        except ValueError:
            confidence["transaction_amount"] = 0.0
    else:
        confidence["transaction_amount"] = 0.0

    # Transaction date — ISO or DD/MM/YYYY
    date_match = re.search(
        r"(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4}|\d{2}-\d{2}-\d{4})", text
    )
    if date_match:
        raw_date = date_match.group(1)
        # Normalise to ISO
        if "/" in raw_date or (raw_date[2] == "-" and len(raw_date) == 10):
            parts = re.split(r"[/\-]", raw_date)
            if len(parts[0]) == 2:  # DD/MM/YYYY
                raw_date = f"{parts[2]}-{parts[1]}-{parts[0]}"
        result.transaction_date = raw_date
        confidence["transaction_date"] = 0.75
    else:
        confidence["transaction_date"] = 0.0

    # Sender / receiver — look for phone numbers or names near keywords
    sender_match = re.search(
        r"(?:de|from|expéditeur)[:\s]+([+\d\w\s]{5,30})", text, re.IGNORECASE
    )
    result.sender_id = sender_match.group(1).strip() if sender_match else None
    confidence["sender_id"] = 0.65 if sender_match else 0.0

    receiver_match = re.search(
        r"(?:à|to|destinataire|bénéficiaire)[:\s]+([+\d\w\s]{5,30})", text, re.IGNORECASE
    )
    result.receiver_id = receiver_match.group(1).strip() if receiver_match else None
    confidence["receiver_id"] = 0.65 if receiver_match else 0.0

    # Transaction type
    type_match = re.search(
        r"\b(envoi|réception|paiement|retrait|dépôt|transfert)\b", text, re.IGNORECASE
    )
    result.transaction_type = type_match.group(1).lower() if type_match else None
    confidence["transaction_type"] = 0.85 if type_match else 0.0

    result.confidence_scores = confidence
    return result


async def _extract_with_gpt_vision(image_bytes: bytes, mime_type: str) -> OCRResult:
    """Extract fields using GPT-4 Vision (runs in thread pool)."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _gpt_vision_sync, image_bytes, mime_type)


def _gpt_vision_sync(image_bytes: bytes, mime_type: str) -> OCRResult:
    """Synchronous GPT Vision extraction."""
    import base64

    try:
        import openai
    except ImportError as exc:
        raise OCRServiceError("openai package not installed for gpt-vision engine") from exc

    import os
    client = openai.OpenAI(api_key=os.environ.get("OPENAI_API_KEY", ""))

    b64 = base64.b64encode(image_bytes).decode()
    prompt = (
        "Extract the following fields from this Mobile Money receipt image and return "
        "a JSON object with keys: transaction_amount (number in XAF), transaction_date "
        "(ISO 8601 string), sender_id (string), receiver_id (string), transaction_type "
        "(one of: envoi, réception, paiement, retrait, dépôt, transfert). "
        "Also include a confidence_scores object with a float 0-1 for each field. "
        "Return ONLY valid JSON, no markdown."
    )

    response = client.chat.completions.create(
        model="gpt-4o",
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{b64}"},
                    },
                ],
            }
        ],
        max_tokens=512,
    )

    raw = response.choices[0].message.content.strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise OCRServiceError(f"GPT Vision returned invalid JSON: {raw[:200]}") from exc

    result = OCRResult(
        transaction_amount=data.get("transaction_amount"),
        transaction_date=data.get("transaction_date"),
        sender_id=data.get("sender_id"),
        receiver_id=data.get("receiver_id"),
        transaction_type=data.get("transaction_type"),
        confidence_scores=data.get("confidence_scores", {}),
    )
    return result
