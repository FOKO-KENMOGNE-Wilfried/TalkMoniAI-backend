"""
FinAdvisor router — Requirements 5, 6, 7

Endpoints:
  POST  /advisor/lexifinance          — LexiFinance: explain a financial term
  GET   /advisor/score/{prospect_id}  — SmartScorer: score display + interpretation
  POST  /advisor/coach                — CoachMboa: spending advice
"""

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db import models

router = APIRouter(prefix="/api/advisor", tags=["FinAdvisor"])


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class LexiFinanceRequest(BaseModel):
    term: str = Field(..., min_length=1, max_length=200)
    language: str  # validated in endpoint — "FR" or "Pidgin"


class LexiFinanceResponse(BaseModel):
    term: str
    language: str
    explanation: str
    fallback: bool = False


class RecommendationObject(BaseModel):
    product_name: str
    max_credit_xaf: int


class ScoreInterpretationResponse(BaseModel):
    prospect_id: str
    score_value: int
    eligibility_classification: str
    interpretation: str
    recommendation: RecommendationObject | None = None
    improvement_actions: list[str] | None = None
    partial_score_notice: str | None = None


class CoachRequest(BaseModel):
    prospect_id: str


class AdviceItem(BaseModel):
    title: str
    body: str


class CoachResponse(BaseModel):
    prospect_id: str
    advice_items: list[AdviceItem]
    language: str


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/lexifinance", response_model=LexiFinanceResponse)
async def lexifinance(
    body: LexiFinanceRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """
    Explain a financial term in French or Cameroonian Pidgin.
    Requirements 5.1 – 5.7
    """
    # Validate language (Requirement 5.5)
    if body.language not in ("FR", "Pidgin"):
        raise HTTPException(
            status_code=422,
            detail="Invalid language. Accepted values: 'FR', 'Pidgin'.",
        )

    start_ms = int(time.time() * 1000)

    try:
        from app.agents.fin_advisor import explain_term
        result = await explain_term(term=body.term, language=body.language, db=db)
        used_fallback = result.get("fallback", False)
        explanation = result["explanation"]
    except Exception:
        from app.agents.fin_advisor import _get_fallback_explanation
        used_fallback = True
        explanation = _get_fallback_explanation(body.term, body.language)

    latency_ms = int(time.time() * 1000) - start_ms

    # Persist log record (Requirement 5.7)
    log = models.LexiFinanceLog(
        id=str(uuid.uuid4()),
        term=body.term,
        language=body.language,
        used_fallback=used_fallback,
        response_latency_ms=max(1, latency_ms),
        created_at=datetime.now(timezone.utc),
    )
    db.add(log)

    return LexiFinanceResponse(
        term=body.term,
        language=body.language,
        explanation=explanation,
        fallback=used_fallback,
    )


@router.get("/score/{prospect_id}", response_model=ScoreInterpretationResponse)
async def get_score_interpretation(
    prospect_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """
    Return score value, eligibility classification, and interpretation.
    Requirements 6.1 – 6.7
    """
    # Fetch prospect (Utilisateur) — Requirement 6.7
    p_result = await db.execute(
        select(models.Utilisateur).where(models.Utilisateur.id == prospect_id)
    )
    prospect = p_result.scalar_one_or_none()
    if prospect is None:
        raise HTTPException(status_code=404, detail="Prospect not found.")

    # Fetch most recent score — Requirement 6.7
    s_result = await db.execute(
        select(models.Score)
        .where(models.Score.utilisateur_id == prospect_id)
        .order_by(models.Score.computed_at.desc())
        .limit(1)
    )
    score = s_result.scalar_one_or_none()
    if score is None:
        raise HTTPException(status_code=404, detail="No score found for this prospect.")

    v = score.valeur
    classification, recommendation, improvement_actions = _classify(v)

    # Fetch session language via Conversation
    lang = "FR"
    conv_result = await db.execute(
        select(models.Conversation)
        .where(models.Conversation.utilisateur_id == prospect_id)
        .order_by(models.Conversation.demarree.desc())
        .limit(1)
    )
    conversation = conv_result.scalar_one_or_none()
    if conversation:
        lang = conversation.language or "FR"

    interpretation = _build_interpretation(v, classification, lang)
    partial_notice = (
        "Ce score est basé sur des données incomplètes et peut changer après soumission de documents."
        if score.partial_score else None
    )

    return ScoreInterpretationResponse(
        prospect_id=prospect_id,
        score_value=v,
        eligibility_classification=classification,
        interpretation=interpretation,
        recommendation=recommendation,
        improvement_actions=improvement_actions,
        partial_score_notice=partial_notice,
    )


@router.post("/coach", response_model=CoachResponse)
async def coach(
    body: CoachRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """
    Return personalised spending advice for a prospect.
    Requirements 7.1 – 7.6
    """
    # Validate prospect exists (Requirement 7.4)
    p_result = await db.execute(
        select(models.Utilisateur).where(models.Utilisateur.id == body.prospect_id)
    )
    prospect = p_result.scalar_one_or_none()
    if prospect is None:
        raise HTTPException(status_code=422, detail="Prospect not found.")

    # Fetch session language
    lang = "FR"
    conv_result = await db.execute(
        select(models.Conversation)
        .where(models.Conversation.utilisateur_id == body.prospect_id)
        .order_by(models.Conversation.demarree.desc())
        .limit(1)
    )
    conversation = conv_result.scalar_one_or_none()
    if conversation:
        lang = conversation.language or "FR"

    # Fetch most recent score
    s_result = await db.execute(
        select(models.Score)
        .where(models.Score.utilisateur_id == body.prospect_id)
        .order_by(models.Score.computed_at.desc())
        .limit(1)
    )
    score = s_result.scalar_one_or_none()
    score_value = score.valeur if score else None

    try:
        from app.agents.fin_advisor import get_coaching_advice
        advice_items = await get_coaching_advice(
            prospect=prospect, score_value=score_value, language=lang, db=db
        )
    except Exception:
        from app.agents.fin_advisor import _DEFAULT_ADVICE
        fallback = _DEFAULT_ADVICE.get(lang, _DEFAULT_ADVICE["FR"])
        advice_items = [AdviceItem(title=i["title"], body=i["body"]) for i in fallback]

    # Persist coaching advice record (Requirement 7.6)
    record = models.CoachingAdvice(
        id=str(uuid.uuid4()),
        utilisateur_id=body.prospect_id,
        advice_items=[a.model_dump() for a in advice_items],
        language=lang,
        created_at=datetime.now(timezone.utc),
    )
    db.add(record)

    return CoachResponse(
        prospect_id=body.prospect_id,
        advice_items=advice_items,
        language=lang,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _classify(v: int):
    """Return (classification, recommendation, improvement_actions) for a score value."""
    if 70 <= v <= 79:
        return (
            "Eligible",
            RecommendationObject(product_name="Crédit Standard", max_credit_xaf=200_000),
            None,
        )
    if 80 <= v <= 89:
        return (
            "Eligible",
            RecommendationObject(product_name="Crédit Plus", max_credit_xaf=350_000),
            None,
        )
    if 90 <= v <= 100:
        return (
            "Eligible",
            RecommendationObject(product_name="Crédit Premium", max_credit_xaf=500_000),
            None,
        )
    if 40 <= v <= 69:
        return (
            "Conditionally Eligible",
            None,
            [
                "Augmentez votre épargne mensuelle régulière.",
                "Réduisez vos dépenses non essentielles.",
                "Soumettez vos relevés Mobile Money des 3 derniers mois.",
            ],
        )
    return (
        "Not Eligible",
        None,
        [
            "Constituez une épargne de précaution sur 6 mois.",
            "Diversifiez vos sources de revenus.",
            "Consultez un conseiller financier FinaMboa.",
        ],
    )


def _build_interpretation(v: int, classification: str, lang: str) -> str:
    if lang == "EN":
        return f"Your score is {v}/100 — {classification}."
    if lang == "Pidgin":
        return f"Your score na {v}/100 — {classification}."
    return f"Votre score est de {v}/100 — {classification}."
