"""
InsightManager router — Requirements 8, 9

Endpoints:
  GET  /api/dashboard/kpis                              — KPI summary
  GET  /api/dashboard/prospects                         — paginated prospect list
  GET  /api/dashboard/prospects/{prospect_id}           — prospect detail
  GET  /api/dashboard/prospects/{prospect_id}/report    — auto-generated report
"""

import uuid
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models
from app.db.database import get_db

router = APIRouter(prefix="/api/dashboard", tags=["InsightManager"])


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class KPIResponse(BaseModel):
    total_prospects: int
    by_classification: dict
    average_score: float | None
    new_last_24h: int


class ProspectSummary(BaseModel):
    prospect_id: str
    name: str | None
    activity_type: str | None
    score: int | None
    eligibility_classification: str | None
    created_at: str


class PaginatedProspectResponse(BaseModel):
    data: list[ProspectSummary]
    total_count: int
    total_pages: int
    page: int
    page_size: int


class PersonalInfo(BaseModel):
    name: str | None
    activity_type: str | None
    income_range: str | None
    product_interest: str | None
    language: str | None


class ProspectDetailResponse(BaseModel):
    personal_info: PersonalInfo
    qualification_answers: dict
    ocr_fields: dict | None
    score: dict | None
    eligibility_classification: str | None
    coaching_advice: list


class ReportResponse(BaseModel):
    report_text: str
    generated_at: str
    from_cache: bool


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/kpis", response_model=KPIResponse)
async def get_kpis(db: Annotated[AsyncSession, Depends(get_db)]):
    """
    Return KPI summary computed from the current DB state.
    Requirements 8.1 – 8.3
    """
    total_result = await db.execute(
        select(func.count()).select_from(models.Utilisateur)
        .where(models.Utilisateur.role == "prospect")
    )
    total_prospects = total_result.scalar() or 0

    # New in last 24h — compare naive UTC datetimes
    cutoff = datetime.utcnow() - timedelta(hours=24)
    new_result = await db.execute(
        select(func.count()).select_from(models.Utilisateur)
        .where(models.Utilisateur.role == "prospect")
        .where(models.Utilisateur.created_at >= cutoff)
    )
    new_last_24h = new_result.scalar() or 0

    scores_result = await db.execute(
        select(models.Score.utilisateur_id, models.Score.valeur, models.Score.computed_at)
        .order_by(models.Score.utilisateur_id, models.Score.computed_at.desc())
    )
    all_scores = scores_result.all()

    seen: set[str] = set()
    latest_scores: list[int] = []
    for uid, valeur, _ in all_scores:
        if uid not in seen:
            seen.add(uid)
            latest_scores.append(valeur)

    by_classification = {"Eligible": 0, "Conditionally Eligible": 0, "Not Eligible": 0}
    total_score = 0

    for v in latest_scores:
        total_score += v
        if v >= 70:
            by_classification["Eligible"] += 1
        elif v >= 40:
            by_classification["Conditionally Eligible"] += 1
        else:
            by_classification["Not Eligible"] += 1

    scored_count = len(latest_scores)
    average_score = round(total_score / scored_count, 2) if scored_count > 0 else None

    return KPIResponse(
        total_prospects=total_prospects,
        by_classification=by_classification,
        average_score=average_score,
        new_last_24h=new_last_24h,
    )


@router.get("/prospects", response_model=PaginatedProspectResponse)
async def list_prospects(
    db: Annotated[AsyncSession, Depends(get_db)],
    page: int = Query(default=1, ge=1, description="1-indexed page number"),
    page_size: int = Query(default=20, ge=1, le=100, description="Records per page (1–100)"),
):
    """
    Return a paginated list of prospect summaries ordered by created_at descending.
    Requirements 8.4 – 8.6
    """
    count_result = await db.execute(
        select(func.count()).select_from(models.Utilisateur)
        .where(models.Utilisateur.role == "prospect")
    )
    total_count = count_result.scalar() or 0
    total_pages = max(1, -(-total_count // page_size))

    offset = (page - 1) * page_size
    prospects_result = await db.execute(
        select(models.Utilisateur)
        .where(models.Utilisateur.role == "prospect")
        .order_by(models.Utilisateur.created_at.desc())
        .offset(offset)
        .limit(page_size)
    )
    prospects = prospects_result.scalars().all()

    summaries = []
    for p in prospects:
        s_result = await db.execute(
            select(models.Score)
            .where(models.Score.utilisateur_id == p.id)
            .order_by(models.Score.computed_at.desc())
            .limit(1)
        )
        score = s_result.scalar_one_or_none()
        score_value = score.valeur if score else None
        classification = _classify_value(score_value) if score_value is not None else None

        summaries.append(ProspectSummary(
            prospect_id=p.id,
            name=p.nom_complet,
            activity_type=p.activity_type,
            score=score_value,
            eligibility_classification=classification,
            created_at=p.created_at.isoformat(),
        ))

    return PaginatedProspectResponse(
        data=summaries,
        total_count=total_count,
        total_pages=total_pages,
        page=page,
        page_size=page_size,
    )


@router.get("/prospects/{prospect_id}", response_model=ProspectDetailResponse)
async def get_prospect_detail(
    prospect_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """
    Return full prospect profile including OCR data, score, and coaching advice.
    Requirement 9.1
    """
    p_result = await db.execute(
        select(models.Utilisateur).where(models.Utilisateur.id == prospect_id)
    )
    prospect = p_result.scalar_one_or_none()
    if prospect is None:
        raise HTTPException(status_code=404, detail="Prospect not found.")

    ocr_fields = None
    doc_result = await db.execute(
        select(models.Document)
        .where(models.Document.utilisateur_id == prospect_id)
        .where(models.Document.type_document == "mobile_money_screenshot")
        .order_by(models.Document.created_at.desc())
        .limit(1)
    )
    doc = doc_result.scalar_one_or_none()
    if doc:
        tx_result = await db.execute(
            select(models.Transaction)
            .where(models.Transaction.document_id == doc.id)
            .limit(1)
        )
        tx = tx_result.scalar_one_or_none()
        ocr_fields = {
            "transaction_amount": str(tx.montant) if tx else None,
            "transaction_date": tx.date_transaction.isoformat() if tx and tx.date_transaction else None,
            "sender_id": tx.contrepartie if tx else None,
            "receiver_id": None,
            "transaction_type": tx.type_transaction if tx else None,
            "confidence_scores": doc.confidence_scores,
        }

    s_result = await db.execute(
        select(models.Score)
        .where(models.Score.utilisateur_id == prospect_id)
        .order_by(models.Score.computed_at.desc())
        .limit(1)
    )
    score = s_result.scalar_one_or_none()
    score_data = None
    classification = None
    if score:
        score_data = {
            "value": score.valeur,
            "partial_score": score.partial_score,
            "factor_weights": score.factor_weights,
            "computed_at": score.computed_at.isoformat(),
        }
        classification = _classify_value(score.valeur)

    ca_result = await db.execute(
        select(models.CoachingAdvice)
        .where(models.CoachingAdvice.utilisateur_id == prospect_id)
        .order_by(models.CoachingAdvice.created_at.desc())
        .limit(1)
    )
    coaching = ca_result.scalar_one_or_none()
    coaching_items = coaching.advice_items if coaching else []
    if isinstance(coaching_items, str):
        import json
        coaching_items = json.loads(coaching_items)

    lang = prospect.langue or "FR"
    conv_result = await db.execute(
        select(models.Conversation)
        .where(models.Conversation.utilisateur_id == prospect_id)
        .order_by(models.Conversation.demarree.desc())
        .limit(1)
    )
    conv = conv_result.scalar_one_or_none()
    if conv:
        lang = conv.language or lang

    return ProspectDetailResponse(
        personal_info=PersonalInfo(
            name=prospect.nom_complet,
            activity_type=prospect.activity_type,
            income_range=prospect.income_range,
            product_interest=prospect.product_interest,
            language=lang,
        ),
        qualification_answers={
            "name": prospect.nom_complet,
            "activity_type": prospect.activity_type,
            "income_range": prospect.income_range,
            "product_interest": prospect.product_interest,
        },
        ocr_fields=ocr_fields,
        score=score_data,
        eligibility_classification=classification,
        coaching_advice=coaching_items or [],
    )


@router.get("/prospects/{prospect_id}/report", response_model=ReportResponse)
async def get_prospect_report(
    prospect_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """
    Return a cached or freshly generated LLM report for a prospect.
    Requirements 9.2 – 9.7
    """
    p_result = await db.execute(
        select(models.Utilisateur).where(models.Utilisateur.id == prospect_id)
    )
    prospect = p_result.scalar_one_or_none()
    if prospect is None:
        raise HTTPException(status_code=404, detail="Prospect not found.")

    r_result = await db.execute(
        select(models.Report).where(models.Report.utilisateur_id == prospect_id)
    )
    report = r_result.scalar_one_or_none()
    now = datetime.utcnow()

    if report:
        generated = report.generated_at
        if (now - generated) < timedelta(minutes=60):
            return ReportResponse(
                report_text=report.report_text,
                generated_at=report.generated_at.isoformat(),
                from_cache=True,
            )

    s_result = await db.execute(
        select(models.Score)
        .where(models.Score.utilisateur_id == prospect_id)
        .order_by(models.Score.computed_at.desc())
        .limit(1)
    )
    score = s_result.scalar_one_or_none()
    score_value = score.valeur if score else None
    classification = _classify_value(score_value) if score_value is not None else "Non évalué"

    report_text = None
    try:
        from app.agents.insight_manager import generate_report
        report_text = await generate_report(prospect=prospect, score=score, db=db)
    except Exception:
        pass

    if not report_text:
        report_text = (
            f"Rapport de prospect — {prospect.nom_complet or 'Inconnu'}\n\n"
            f"Profil : {prospect.activity_type or 'Non précisé'}, "
            f"revenus {prospect.income_range or 'Non précisé'}, "
            f"intérêt pour {prospect.product_interest or 'Non précisé'}.\n\n"
            f"Score de crédit : {score_value if score_value is not None else 'Non disponible'}/100 "
            f"— {classification}.\n\n"
            "Action recommandée : "
            + (
                "Contacter le prospect pour finaliser le dossier de crédit."
                if score_value and score_value >= 70
                else "Accompagner le prospect dans l'amélioration de son profil financier."
            )
        )

    if report:
        await db.delete(report)
        await db.flush()

    new_report = models.Report(
        id=str(uuid.uuid4()),
        utilisateur_id=prospect_id,
        report_text=report_text,
        generated_at=now,
    )
    db.add(new_report)

    return ReportResponse(
        report_text=report_text,
        generated_at=now.isoformat(),
        from_cache=False,
    )


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _classify_value(v: int) -> str:
    if v >= 70:
        return "Eligible"
    if v >= 40:
        return "Conditionally Eligible"
    return "Not Eligible"
