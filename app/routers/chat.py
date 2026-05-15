"""
Chat router — Requirements 1, 2, 3

Endpoints (original):
  POST   /api/chat/session                              — create a new session
  POST   /api/chat/message                              — send a message
  GET    /api/chat/session/{session_id}/history         — retrieve message history
  POST   /api/chat/session/{session_id}/upload          — upload a MoMo screenshot

Frontend contract endpoints (conversations_router):
  POST   /api/conversations                             — create conversation (alias)
  POST   /api/conversations/{id}/messages               — send message (alias)
  GET    /api/conversations/{id}/messages               — get messages
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import Conversation, Message, Utilisateur

router = APIRouter(prefix="/api/chat", tags=["Chat"])

# Frontend contract router — all /api/conversations/* endpoints
conversations_router = APIRouter(prefix="/api/conversations", tags=["Conversations"])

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


class ConversationCreateResponse(BaseModel):
    """Shape returned by POST /api/conversations."""
    id: str
    utilisateur_id: str
    agent_type: str
    statut: str
    language: str
    created_at: str


class SendMessageRequest(BaseModel):
    """Body for POST /api/conversations/{id}/messages."""
    message: str = Field(..., min_length=1, max_length=1000)


class SendMessageResponse(BaseModel):
    """Response from POST /api/conversations/{id}/messages."""
    id: str
    conversation_id: str
    emetteur: str
    contenu: str
    type_message: str
    timestamp: str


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
    now = datetime.utcnow()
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
        emetteur="agent",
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

    now = datetime.utcnow()
    last_active = conversation.last_active_at
    # Both are naive UTC — compare directly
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
        timestamp=datetime.utcnow(),
    )
    db.add(assistant_msg)

    # Update session activity timestamp
    conversation.last_active_at = datetime.utcnow()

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
# Frontend contract endpoints — /api/conversations/*
# ---------------------------------------------------------------------------

@conversations_router.post("", response_model=ConversationCreateResponse, status_code=201)
async def create_conversation(db: Annotated[AsyncSession, Depends(get_db)]):
    """
    Create a new conversation (session).
    Frontend calls: POST /api/conversations
    Returns the conversation object with its id.
    """
    now = datetime.utcnow()
    session_id = str(uuid.uuid4())

    utilisateur = Utilisateur(
        id=str(uuid.uuid4()),
        telephone=f"demo_{session_id[:8]}",
        role="prospect",
        langue="fr",
        created_at=now,
    )
    db.add(utilisateur)
    await db.flush()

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

    # Opening greeting
    greeting = Message(
        id=str(uuid.uuid4()),
        conversation_id=session_id,
        emetteur="agent",
        contenu=(
            "Bonjour ! Je suis ProspectBot, votre assistant financier FinaMboa. "
            "Je vais vous aider à découvrir nos produits financiers. "
            "Puis-je avoir votre nom complet ?"
        ),
        type_message="text",
        timestamp=now,
    )
    db.add(greeting)

    return ConversationCreateResponse(
        id=session_id,
        utilisateur_id=utilisateur.id,
        agent_type="ProspectBot",
        statut="active",
        language="FR",
        created_at=now.isoformat(),
    )


@conversations_router.post("/{conversation_id}/messages", response_model=SendMessageResponse)
async def send_conversation_message(
    conversation_id: str,
    body: SendMessageRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """
    Send a message in a conversation and get the AI response.
    Frontend calls: POST /api/conversations/{id}/messages
    Returns the assistant's reply as a message object.
    """
    if not body.message.strip():
        raise HTTPException(status_code=422, detail="Message must not be empty.")

    result = await db.execute(
        select(Conversation).where(Conversation.id == conversation_id)
    )
    conversation = result.scalar_one_or_none()
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    now = datetime.utcnow()
    delta = (now - conversation.last_active_at).total_seconds()
    if delta > 86400:
        raise HTTPException(status_code=404, detail="Conversation has expired.")

    # Persist user message
    user_msg = Message(
        id=str(uuid.uuid4()),
        conversation_id=conversation_id,
        emetteur="user",
        contenu=body.message,
        type_message="text",
        timestamp=now,
    )
    db.add(user_msg)
    await db.flush()

    # Get AI response
    try:
        from app.agents.prospect_bot import handle_message
        ai_text = await handle_message(
            session=conversation, user_message=body.message, db=db
        )
    except Exception:
        ai_text = "Je traite votre demande. Veuillez patienter."

    reply_time = datetime.utcnow()
    assistant_msg = Message(
        id=str(uuid.uuid4()),
        conversation_id=conversation_id,
        emetteur="agent",
        contenu=ai_text,
        type_message="text",
        timestamp=reply_time,
    )
    db.add(assistant_msg)
    conversation.last_active_at = reply_time

    return SendMessageResponse(
        id=assistant_msg.id,
        conversation_id=conversation_id,
        emetteur="agent",
        contenu=ai_text,
        type_message="text",
        timestamp=reply_time.isoformat(),
    )


@conversations_router.get("/{conversation_id}/messages", response_model=ConversationMessagesResponse)
async def get_conversation_messages(
    conversation_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """
    Return all messages for a conversation ordered by timestamp ascending.
    Frontend calls: GET /api/conversations/{id}/messages
    """
    result = await db.execute(
        select(Conversation).where(Conversation.id == conversation_id)
    )
    if result.scalar_one_or_none() is None:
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
