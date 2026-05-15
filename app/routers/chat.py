"""
Chat router — Requirements 1, 2, 3

Endpoints:
  POST   /chat/session                              — create a new session
  POST   /chat/message                              — send a message
  GET    /chat/session/{session_id}/history         — retrieve message history
  POST   /chat/session/{session_id}/upload          — upload a MoMo screenshot

Note: The ORM uses Conversation (session) and Utilisateur (prospect).
A placeholder Utilisateur is created alongside each new Conversation so the
FK constraint is satisfied during the MVP demo phase.
"""

import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import Conversation, Message, Utilisateur

router = APIRouter(prefix="/api/chat", tags=["Chat"])

# Alias router for the frontend contract: /api/conversations/:id/messages
conversations_router = APIRouter(prefix="/api/conversations", tags=["Chat"])

ALLOWED_MIME_TYPES = {"image/jpeg", "image/png"}
MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class SessionResponse(BaseModel):
    session_id: str


class MessageRequest(BaseModel):
    session_id: str
    message: str = Field(..., min_length=1, max_length=1000)


class MessageResponse(BaseModel):
    session_id: str
    response: str


class ChatMessage(BaseModel):
    """Message shape matching the DB column names — used by the frontend."""
    id: str
    conversation_id: str
    emetteur: str        # "user" | "assistant"
    contenu: str
    type_message: str
    timestamp: str


class HistoryResponse(BaseModel):
    session_id: str
    messages: list[ChatMessage]


class ConversationMessagesResponse(BaseModel):
    """Shape expected by GET /api/conversations/:id/messages (README §3.2.1)."""
    messages: list[ChatMessage]


class UploadResponse(BaseModel):
    session_id: str
    extracted_fields: dict
    warnings: list[dict] = []


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/session", response_model=SessionResponse, status_code=201)
async def create_session(db: Annotated[AsyncSession, Depends(get_db)]):
    """
    Create a new chat session and return its UUID.
    Requirement 1.1
    """
    now = datetime.now(timezone.utc)
    session_id = str(uuid.uuid4())

    # Create a placeholder Utilisateur (prospect) to satisfy the FK
    utilisateur = Utilisateur(
        id=str(uuid.uuid4()),
        telephone=f"demo_{session_id[:8]}",  # placeholder phone
        role="prospect",
        langue="fr",
        created_at=now,
    )
    db.add(utilisateur)
    await db.flush()

    # Create the Conversation (Session)
    conversation = Conversation(
        id=session_id,
        utilisateur_id=utilisateur.id,
        agent_type="ProspectBot",
        statut="active",
        demarree=now,
        language="FR",
        last_active_at=now,
    )
    db.add(conversation)
    await db.flush()

    # ProspectBot opening greeting (Requirement 2.1)
    greeting = Message(
        id=str(uuid.uuid4()),
        conversation_id=session_id,
        emetteur="assistant",
        contenu=(
            "Bonjour ! Je suis ProspectBot, votre assistant financier FinaMboa. "
            "Je vais vous aider à découvrir nos produits financiers. "
            "Puis-je avoir votre nom complet ?"
        ),
        type_message="text",
        timestamp=now,
    )
    db.add(greeting)

    return SessionResponse(session_id=session_id)


@router.post("/message", response_model=MessageResponse)
async def send_message(
    body: MessageRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """
    Send a user message and receive an AI response.
    Requirements 1.2 – 1.6
    """
    # Validate message is not whitespace-only (Requirement 1.6)
    if not body.message.strip():
        raise HTTPException(
            status_code=422,
            detail="Message must not be empty or whitespace-only.",
        )

    # Fetch conversation and check existence / expiry (Requirement 1.3)
    result = await db.execute(
        select(Conversation).where(Conversation.id == body.session_id)
    )
    conversation = result.scalar_one_or_none()

    if conversation is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    now = datetime.now(timezone.utc)
    last_active = conversation.last_active_at
    if last_active.tzinfo is None:
        last_active = last_active.replace(tzinfo=timezone.utc)
    delta = (now - last_active).total_seconds()
    if delta > 86400:  # 24 hours
        raise HTTPException(
            status_code=404,
            detail="Session has expired (inactive for more than 24 hours).",
        )

    # Persist user message (Requirement 1.4)
    user_msg = Message(
        id=str(uuid.uuid4()),
        conversation_id=body.session_id,
        emetteur="user",
        contenu=body.message,
        type_message="text",
        timestamp=now,
    )
    db.add(user_msg)
    await db.flush()

    # Delegate to ProspectBot agent
    try:
        from app.agents.prospect_bot import handle_message
        ai_response = await handle_message(
            session=conversation, user_message=body.message, db=db
        )
    except ImportError:
        ai_response = (
            "Je traite votre demande. L'agent ProspectBot sera bientôt disponible."
        )

    # Persist assistant message (Requirement 1.4)
    assistant_msg = Message(
        id=str(uuid.uuid4()),
        conversation_id=body.session_id,
        emetteur="assistant",
        contenu=ai_response,
        type_message="text",
        timestamp=datetime.now(timezone.utc),
    )
    db.add(assistant_msg)

    # Update session activity timestamp
    conversation.last_active_at = datetime.now(timezone.utc)

    return MessageResponse(session_id=body.session_id, response=ai_response)


@router.get("/session/{session_id}/history", response_model=HistoryResponse)
async def get_history(
    session_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """
    Return all messages for a session ordered by timestamp ascending.
    Requirement 1.5
    """
    result = await db.execute(
        select(Conversation).where(Conversation.id == session_id)
    )
    conversation = result.scalar_one_or_none()
    if conversation is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    msgs_result = await db.execute(
        select(Message)
        .where(Message.conversation_id == session_id)
        .order_by(Message.timestamp.asc())
    )
    messages = msgs_result.scalars().all()

    return HistoryResponse(
        session_id=session_id,
        messages=[
            ChatMessage(
                id=m.id,
                conversation_id=m.conversation_id,
                emetteur=m.emetteur,
                contenu=m.contenu,
                type_message=m.type_message,
                timestamp=m.timestamp.isoformat(),
            )
            for m in messages
        ],
    )


@router.post("/session/{session_id}/upload", response_model=UploadResponse)
async def upload_screenshot(
    session_id: str,
    file: Annotated[UploadFile, File(...)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """
    Upload a Mobile Money screenshot for OCR extraction.
    Requirements 3.1 – 3.7
    """
    # Validate session exists (Requirement 3.6)
    result = await db.execute(
        select(Conversation).where(Conversation.id == session_id)
    )
    conversation = result.scalar_one_or_none()
    if conversation is None:
        raise HTTPException(status_code=404, detail="Session not found.")

    # Validate MIME type (Requirement 3.5)
    if file.content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Invalid file type '{file.content_type}'. "
                "Accepted: image/jpeg, image/png."
            ),
        )

    # Read and validate file size (Requirement 3.5)
    image_bytes = await file.read()
    if len(image_bytes) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"File size {len(image_bytes)} bytes exceeds the 5 MB limit.",
        )

    # Invoke OCR service (Requirement 3.2)
    try:
        from app.services.ocr_service import extract_momo_fields
        ocr_result = await extract_momo_fields(
            image_bytes=image_bytes, mime_type=file.content_type
        )
    except ImportError:
        raise HTTPException(
            status_code=422, detail="OCR service not yet available."
        )
    except Exception as exc:
        raise HTTPException(
            status_code=422, detail=f"OCR processing failed: {exc}"
        )

    # Build warnings for low-confidence fields (Requirement 3.3)
    warnings = [
        {"field": field, "value": value, "confidence": conf}
        for field, value, conf in ocr_result.get("low_confidence_fields", [])
    ]

    return UploadResponse(
        session_id=session_id,
        extracted_fields=ocr_result.get("fields", {}),
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Alias endpoint — matches the frontend contract from README §3.2.1
# GET /api/conversations/{conversation_id}/messages
# ---------------------------------------------------------------------------

@conversations_router.get("/{conversation_id}/messages", response_model=ConversationMessagesResponse)
async def get_conversation_messages(
    conversation_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """
    Return all messages for a conversation ordered by timestamp ascending.
    Matches the frontend contract: GET /api/conversations/:id/messages
    Response uses DB field names: emetteur, contenu, type_message, timestamp.
    """
    result = await db.execute(
        select(Conversation).where(Conversation.id == conversation_id)
    )
    conversation = result.scalar_one_or_none()
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    msgs_result = await db.execute(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.timestamp.asc())
    )
    messages = msgs_result.scalars().all()

    return ConversationMessagesResponse(
        messages=[
            ChatMessage(
                id=m.id,
                conversation_id=m.conversation_id,
                emetteur=m.emetteur,
                contenu=m.contenu,
                type_message=m.type_message,
                timestamp=m.timestamp.isoformat(),
            )
            for m in messages
        ]
    )
