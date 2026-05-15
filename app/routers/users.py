"""
Users router — CRUD for Utilisateur (prospects, agents, managers).

Endpoints:
  GET    /api/users                  — list all users (filterable by role)
  GET    /api/users/{user_id}        — get a single user
  POST   /api/users                  — create a user
  PATCH  /api/users/{user_id}        — update a user
  DELETE /api/users/{user_id}        — delete a user
  GET    /api/users/{user_id}/conversations  — user's conversation history
  GET    /api/users/{user_id}/score  — user's latest credit score
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db import models

router = APIRouter(prefix="/api/users", tags=["Users"])


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class UserResponse(BaseModel):
    id: str
    telephone: str
    nom_complet: str | None
    role: str
    langue: str
    institution_id: str | None
    activity_type: str | None
    income_range: str | None
    product_interest: str | None
    created_at: str


class UserCreateRequest(BaseModel):
    telephone: str = Field(..., min_length=6, max_length=20)
    nom_complet: str | None = None
    role: Literal["prospect", "client", "agent", "manager"] = "prospect"
    langue: str = "fr"
    institution_id: str | None = None
    activity_type: str | None = None
    income_range: str | None = None
    product_interest: str | None = None


class UserUpdateRequest(BaseModel):
    nom_complet: str | None = None
    role: Literal["prospect", "client", "agent", "manager"] | None = None
    langue: str | None = None
    institution_id: str | None = None
    activity_type: str | None = None
    income_range: str | None = None
    product_interest: str | None = None


class ConversationSummary(BaseModel):
    id: str
    agent_type: str
    statut: str
    language: str
    demarree: str
    last_active_at: str


class ScoreResponse(BaseModel):
    id: str
    valeur: int
    partial_score: bool
    factor_weights: dict | None
    computed_at: str
    eligibility_classification: str


class PaginatedUsersResponse(BaseModel):
    data: list[UserResponse]
    total_count: int
    page: int
    page_size: int
    total_pages: int


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _to_response(u: models.Utilisateur) -> UserResponse:
    return UserResponse(
        id=u.id,
        telephone=u.telephone,
        nom_complet=u.nom_complet,
        role=u.role,
        langue=u.langue,
        institution_id=u.institution_id,
        activity_type=u.activity_type,
        income_range=u.income_range,
        product_interest=u.product_interest,
        created_at=u.created_at.isoformat(),
    )


def _classify(v: int) -> str:
    if v >= 70:
        return "Eligible"
    if v >= 40:
        return "Conditionally Eligible"
    return "Not Eligible"


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("", response_model=PaginatedUsersResponse)
async def list_users(
    db: Annotated[AsyncSession, Depends(get_db)],
    role: str | None = Query(default=None, description="Filter by role: prospect, client, agent, manager"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
):
    """
    Return a paginated list of users, optionally filtered by role.
    """
    from sqlalchemy import func

    q = select(models.Utilisateur)
    count_q = select(func.count()).select_from(models.Utilisateur)

    if role:
        q = q.where(models.Utilisateur.role == role)
        count_q = count_q.where(models.Utilisateur.role == role)

    total_result = await db.execute(count_q)
    total_count = total_result.scalar() or 0
    total_pages = max(1, -(-total_count // page_size))

    q = q.order_by(models.Utilisateur.created_at.desc())
    q = q.offset((page - 1) * page_size).limit(page_size)

    result = await db.execute(q)
    users = result.scalars().all()

    return PaginatedUsersResponse(
        data=[_to_response(u) for u in users],
        total_count=total_count,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Return a single user by ID."""
    result = await db.execute(
        select(models.Utilisateur).where(models.Utilisateur.id == user_id)
    )
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    return _to_response(user)


@router.post("", response_model=UserResponse, status_code=201)
async def create_user(
    body: UserCreateRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Create a new user."""
    # Check phone uniqueness
    existing = await db.execute(
        select(models.Utilisateur).where(models.Utilisateur.telephone == body.telephone)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="A user with this phone number already exists.")

    user = models.Utilisateur(
        id=str(uuid.uuid4()),
        telephone=body.telephone,
        nom_complet=body.nom_complet,
        role=body.role,
        langue=body.langue,
        institution_id=body.institution_id,
        activity_type=body.activity_type,
        income_range=body.income_range,
        product_interest=body.product_interest,
        created_at=datetime.utcnow(),
    )
    db.add(user)
    await db.flush()
    return _to_response(user)


@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: str,
    body: UserUpdateRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Partially update a user. Only provided fields are changed."""
    result = await db.execute(
        select(models.Utilisateur).where(models.Utilisateur.id == user_id)
    )
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")

    # Only update fields that were explicitly provided
    update_data = body.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(user, field, value)

    await db.flush()
    return _to_response(user)


@router.delete("/{user_id}", status_code=204)
async def delete_user(
    user_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Delete a user and all their associated data (cascade)."""
    result = await db.execute(
        select(models.Utilisateur).where(models.Utilisateur.id == user_id)
    )
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")

    await db.delete(user)
    await db.flush()


@router.get("/{user_id}/conversations", response_model=list[ConversationSummary])
async def get_user_conversations(
    user_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Return all conversations for a user, ordered by most recent first."""
    result = await db.execute(
        select(models.Utilisateur).where(models.Utilisateur.id == user_id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="User not found.")

    convs_result = await db.execute(
        select(models.Conversation)
        .where(models.Conversation.utilisateur_id == user_id)
        .order_by(models.Conversation.demarree.desc())
    )
    convs = convs_result.scalars().all()

    return [
        ConversationSummary(
            id=c.id,
            agent_type=c.agent_type,
            statut=c.statut,
            language=c.language,
            demarree=c.demarree.isoformat(),
            last_active_at=c.last_active_at.isoformat(),
        )
        for c in convs
    ]


@router.get("/{user_id}/score", response_model=ScoreResponse)
async def get_user_score(
    user_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Return the most recent credit score for a user."""
    result = await db.execute(
        select(models.Utilisateur).where(models.Utilisateur.id == user_id)
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="User not found.")

    score_result = await db.execute(
        select(models.Score)
        .where(models.Score.utilisateur_id == user_id)
        .order_by(models.Score.computed_at.desc())
        .limit(1)
    )
    score = score_result.scalar_one_or_none()
    if score is None:
        raise HTTPException(status_code=404, detail="No score found for this user.")

    return ScoreResponse(
        id=score.id,
        valeur=score.valeur,
        partial_score=score.partial_score,
        factor_weights=score.factor_weights,
        computed_at=score.computed_at.isoformat(),
        eligibility_classification=_classify(score.valeur),
    )
