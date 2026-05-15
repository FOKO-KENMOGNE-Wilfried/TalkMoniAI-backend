"""
ProspectBot agent — multilingual qualification flow.

Responsibilities:
- Detect language preference from user messages
- Drive the 4-field qualification flow within ≤5 turns
- Persist Prospect (Utilisateur) record on completion
- Trigger credit scoring asynchronously

Requirements: 2.1 – 2.6
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Conversation, Utilisateur, Score
from app.services.llm_service import LLMServiceError, complete
from app.services.scoring_service import compute_score

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Language detection keywords
# ---------------------------------------------------------------------------
LANGUAGE_KEYWORDS = {
    "english": "EN",
    "anglais": "EN",
    "pidgin": "Pidgin",
    "français": "FR",
    "francais": "FR",
}

# ---------------------------------------------------------------------------
# Fallback messages per language (Requirement 2.6)
# ---------------------------------------------------------------------------
FALLBACK_MESSAGES = {
    "FR": (
        "Je suis désolé, je rencontre des difficultés techniques. "
        "Veuillez réessayer dans quelques instants."
    ),
    "EN": (
        "I'm sorry, I'm experiencing technical difficulties. "
        "Please try again in a moment."
    ),
    "Pidgin": (
        "Sorry, I get technical problem. "
        "Abeg try again small time."
    ),
}

# ---------------------------------------------------------------------------
# System prompt template
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """You are ProspectBot, a friendly financial qualification assistant for FinaMboa, 
a financial services platform in Cameroon. Your job is to collect exactly four pieces of information 
from the prospect through natural conversation:

1. Full name (nom complet)
2. Activity type (type d'activité) — must be one of: commerçant, gestionnaire de tontine, 
   agriculteur, artisan, salarié informel, autre
3. Monthly income range (tranche de revenus mensuels) in XAF — must be one of:
   moins de 50 000, 50 000 - 100 000, 100 000 - 200 000, 200 000 - 500 000, 
   500 000 - 1 000 000, plus de 1 000 000
4. Financial product interest (intérêt produit financier) — must be one of: 
   crédit, épargne, assurance, autre

Respond in {language}. Be warm, concise, and guide the prospect step by step.
If the prospect has already provided some information, acknowledge it and ask for the next missing field.
Do NOT ask for more than one field at a time.
"""

EXTRACTION_PROMPT = """Given the following conversation history, extract the four qualification fields 
if they have been provided. Return a JSON object with these exact keys:
- "name": string or null
- "activity_type": string or null (must be one of: commerçant, gestionnaire de tontine, agriculteur, artisan, salarié informel, autre)
- "income_range": string or null (must be one of: moins de 50 000, 50 000 - 100 000, 100 000 - 200 000, 200 000 - 500 000, 500 000 - 1 000 000, plus de 1 000 000)
- "product_interest": string or null (must be one of: crédit, épargne, assurance, autre)
- "all_collected": boolean (true only when ALL four fields are non-null)

Conversation history:
{history}

Return ONLY valid JSON, no markdown, no explanation.
"""


async def handle_message(
    session: Conversation,
    user_message: str,
    db: AsyncSession,
) -> str:
    """
    Process a user message and return the ProspectBot response.

    Requirements: 2.1 – 2.6
    """
    # Detect language preference (Requirement 2.2)
    lower_msg = user_message.lower()
    for keyword, lang_code in LANGUAGE_KEYWORDS.items():
        if keyword in lower_msg:
            session.language = lang_code
            break

    lang = session.language or "FR"

    # Fetch conversation history for context
    from app.db.models import Message
    msgs_result = await db.execute(
        select(Message)
        .where(Message.conversation_id == session.id)
        .order_by(Message.timestamp.asc())
    )
    messages = msgs_result.scalars().all()

    # Build history string for LLM
    history_lines = [f"{m.emetteur}: {m.contenu}" for m in messages]
    history_lines.append(f"user: {user_message}")
    history_text = "\n".join(history_lines)

    # Check if prospect already exists for this session
    prospect_result = await db.execute(
        select(Utilisateur)
        .where(Utilisateur.id == session.utilisateur_id)
    )
    prospect = prospect_result.scalar_one_or_none()

    # If qualification is already complete, switch to general advisor mode
    if prospect and prospect.activity_type and prospect.income_range and prospect.product_interest and prospect.nom_complet:
        return await _advisor_response(prospect, user_message, lang)

    # Try to extract qualification fields from conversation
    try:
        extraction_response = await complete(
            prompt=EXTRACTION_PROMPT.format(history=history_text),
            system="You are a data extraction assistant. Return only valid JSON.",
            max_tokens=512,
        )
        fields = _parse_extraction(extraction_response)
    except LLMServiceError as exc:
        logger.error(
            "LLM extraction failed for session %s at %s: %s",
            session.id,
            datetime.now(timezone.utc).isoformat(),
            exc,
        )
        return FALLBACK_MESSAGES.get(lang, FALLBACK_MESSAGES["FR"])

    # If all fields collected, persist prospect and compute score
    if fields.get("all_collected"):
        await _complete_qualification(session, prospect, fields, db)
        if lang == "EN":
            return (
                f"Thank you, {fields['name']}! Your qualification is complete. "
                "I'm computing your preliminary credit score now. "
                "You can check your score and get personalized advice from FinAdvisor."
            )
        if lang == "Pidgin":
            return (
                f"Thank you, {fields['name']}! Your qualification don complete. "
                "I dey calculate your credit score now. "
                "You fit check your score and get advice from FinAdvisor."
            )
        return (
            f"Merci, {fields['name']} ! Votre qualification est complète. "
            "Je calcule votre score de crédit préliminaire. "
            "Vous pouvez consulter votre score et obtenir des conseils personnalisés via FinAdvisor."
        )

    # Generate next conversational turn
    try:
        response = await complete(
            prompt=f"The prospect just said: {user_message}\n\nConversation so far:\n{history_text}",
            system=SYSTEM_PROMPT.format(language=_lang_name(lang)),
            max_tokens=300,
        )
        return response
    except LLMServiceError as exc:
        logger.error(
            "LLM response failed for session %s at %s: %s",
            session.id,
            datetime.now(timezone.utc).isoformat(),
            exc,
        )
        return FALLBACK_MESSAGES.get(lang, FALLBACK_MESSAGES["FR"])


async def _complete_qualification(
    session: Conversation,
    prospect: Utilisateur,
    fields: dict,
    db: AsyncSession,
) -> None:
    """Persist qualification data and compute initial score."""
    now = datetime.now(timezone.utc)

    # Update the existing Utilisateur record with qualification data
    prospect.nom_complet = fields.get("name")
    prospect.activity_type = fields.get("activity_type")
    prospect.income_range = fields.get("income_range")
    prospect.product_interest = fields.get("product_interest")
    prospect.langue = session.language or "FR"

    await db.flush()

    # Compute and persist score (Requirement 4.1)
    scoring_result = compute_score(
        income_range=prospect.income_range,
        activity_type=prospect.activity_type,
        fields_answered=4,
        ocr_transaction_volume=None,  # no OCR yet
    )

    score = Score(
        id=str(uuid.uuid4()),
        utilisateur_id=prospect.id,
        valeur=scoring_result.value,
        partial_score=scoring_result.partial_score,
        factor_weights=scoring_result.factor_weights,
        computed_at=now,
        calcule_le=now,
    )
    db.add(score)
    await db.flush()

    logger.info(
        "Qualification complete for prospect %s, score=%d",
        prospect.id,
        scoring_result.value,
    )


async def _advisor_response(prospect: Utilisateur, user_message: str, lang: str) -> str:
    """Simple response when qualification is already done."""
    if lang == "EN":
        return (
            f"Hello {prospect.nom_complet}! Your profile is already complete. "
            "You can use FinAdvisor to check your score and get financial advice."
        )
    if lang == "Pidgin":
        return (
            f"Hello {prospect.nom_complet}! Your profile don complete already. "
            "You fit use FinAdvisor to check your score and get financial advice."
        )
    return (
        f"Bonjour {prospect.nom_complet} ! Votre profil est déjà complet. "
        "Vous pouvez utiliser FinAdvisor pour consulter votre score et obtenir des conseils financiers."
    )


def _parse_extraction(response: str) -> dict:
    """Parse the LLM extraction response, returning a safe dict."""
    try:
        # Strip markdown code fences if present
        text = response.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        return json.loads(text)
    except (json.JSONDecodeError, IndexError):
        return {"all_collected": False}


def _lang_name(code: str) -> str:
    return {"FR": "French", "EN": "English", "Pidgin": "Cameroonian Pidgin"}.get(code, "French")
