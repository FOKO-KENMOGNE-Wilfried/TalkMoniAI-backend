"""
SQLAlchemy 2.x async ORM models for FinaMboa.

Table mapping (design entity → actual SQL table):
  Session         → conversation
  Message         → message
  Prospect        → utilisateur
  OCRResult       → document (metadata + OCR status) + transaction (extracted rows)
  Score           → score
  CoachingAdvice  → coaching_advice  (new table)
  Report          → report           (new table)
  LexiFinanceLog  → lexi_finance_log (new table, no FKs)
  Institution     → institution      (kept as-is)
  Offer           → offre            (kept as-is)

Requirements: 10.1, 10.4
"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    Date,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import JSON


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------

class Base(DeclarativeBase):
    """Shared declarative base for all ORM models."""
    pass


# ---------------------------------------------------------------------------
# Helpers — use JSONB on PostgreSQL, plain JSON on SQLite
# ---------------------------------------------------------------------------

# SQLAlchemy will use JSONB when the dialect is PostgreSQL and fall back to
# JSON (TEXT-backed) for SQLite.  We expose a single alias so models stay
# dialect-agnostic.
JsonColumn = JSON().with_variant(JSONB(), "postgresql")


# ---------------------------------------------------------------------------
# 1. Institution  (institution — kept as-is from DB_Script.sql)
# ---------------------------------------------------------------------------

class Institution(Base):
    __tablename__ = "institution"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    nom: Mapped[str] = mapped_column(String(255), nullable=False)
    type: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # 'microfinance' | 'banque' | 'assurance'
    configuration: Mapped[dict | None] = mapped_column(JsonColumn, default=dict)
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    # Relationships
    utilisateurs: Mapped[list[Utilisateur]] = relationship(
        "Utilisateur", back_populates="institution"
    )


# ---------------------------------------------------------------------------
# 2. Utilisateur / Prospect  (utilisateur)
#    Extends the SQL table with: activity_type, income_range, product_interest
# ---------------------------------------------------------------------------

class Utilisateur(Base):
    """
    Represents both system users (agents, managers) and prospects.
    The 'role' column distinguishes them: 'prospect' | 'client' | 'agent' | 'manager'.
    Extra columns (activity_type, income_range, product_interest) are only
    populated for prospects during the qualification flow.
    """
    __tablename__ = "utilisateur"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    telephone: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    nom_complet: Mapped[str | None] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # 'prospect' | 'client' | 'agent' | 'manager'
    langue: Mapped[str] = mapped_column(String(10), default="fr")
    institution_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("institution.id")
    )
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    # Prospect-specific qualification fields (nullable for non-prospect roles)
    activity_type: Mapped[str | None] = mapped_column(String(50))
    income_range: Mapped[str | None] = mapped_column(String(50))
    product_interest: Mapped[str | None] = mapped_column(String(50))

    # Relationships
    institution: Mapped[Institution | None] = relationship(
        "Institution", back_populates="utilisateurs"
    )
    conversations: Mapped[list[Conversation]] = relationship(
        "Conversation", back_populates="utilisateur"
    )
    documents: Mapped[list[Document]] = relationship(
        "Document", back_populates="utilisateur"
    )
    scores: Mapped[list[Score]] = relationship(
        "Score", back_populates="utilisateur", order_by="Score.computed_at.desc()"
    )
    coaching_advices: Mapped[list[CoachingAdvice]] = relationship(
        "CoachingAdvice", back_populates="utilisateur"
    )
    reports: Mapped[list[Report]] = relationship(
        "Report", back_populates="utilisateur"
    )
    offres: Mapped[list[Offre]] = relationship(
        "Offre", back_populates="utilisateur"
    )


# ---------------------------------------------------------------------------
# 3. Conversation / Session  (conversation)
#    Extends the SQL table with: language, last_active_at
# ---------------------------------------------------------------------------

class Conversation(Base):
    """
    Represents a chat session (design entity: Session).
    Maps to the 'conversation' table.
    last_active_at is updated on every message (see Message.on_insert event or
    service-layer logic).
    """
    __tablename__ = "conversation"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    utilisateur_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("utilisateur.id"), nullable=False
    )
    agent_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # 'ProspectBot' | 'FinAdvisor' | 'InsightManager'
    statut: Mapped[str] = mapped_column(String(20), default="active")
    demarree: Mapped[datetime] = mapped_column(default=datetime.utcnow)
    cloturee: Mapped[datetime | None] = mapped_column(nullable=True)

    # Added columns (not in original DB_Script.sql)
    language: Mapped[str] = mapped_column(String(10), default="fr")
    last_active_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    # Relationships
    utilisateur: Mapped[Utilisateur] = relationship(
        "Utilisateur", back_populates="conversations"
    )
    messages: Mapped[list[Message]] = relationship(
        "Message",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.timestamp.asc()",
    )


# ---------------------------------------------------------------------------
# 4. Message  (message)
#    'role' maps to the 'emetteur' column; values: 'user' | 'assistant'
#    (DB_Script.sql uses 'user' | 'agent' — we extend the CHECK constraint
#     via Alembic migration to also accept 'assistant')
# ---------------------------------------------------------------------------

class Message(Base):
    """
    A single chat message within a Conversation.
    Design field 'role' maps to DB column 'emetteur'.
    Accepted values: 'user', 'assistant' (original SQL had 'user'/'agent').
    """
    __tablename__ = "message"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversation.id", ondelete="CASCADE"), nullable=False
    )
    # 'emetteur' is the physical column name; 'role' is the Python attribute alias
    emetteur: Mapped[str] = mapped_column(
        "emetteur", String(10), nullable=False
    )  # 'user' | 'assistant'
    contenu: Mapped[str] = mapped_column(Text, nullable=False)
    type_message: Mapped[str] = mapped_column(String(20), default="text")
    timestamp: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    # Relationships
    conversation: Mapped[Conversation] = relationship(
        "Conversation", back_populates="messages"
    )

    @property
    def role(self) -> str:
        """Alias for emetteur — used by the service layer."""
        return self.emetteur

    @role.setter
    def role(self, value: str) -> None:
        self.emetteur = value

    @property
    def content(self) -> str:
        """Alias for contenu — used by the service layer."""
        return self.contenu

    @content.setter
    def content(self, value: str) -> None:
        self.contenu = value

    @property
    def created_at(self) -> datetime:
        """Alias for timestamp — used by the service layer."""
        return self.timestamp

    @created_at.setter
    def created_at(self, value: datetime) -> None:
        self.timestamp = value


# ---------------------------------------------------------------------------
# 5. Document  (document)
#    Stores file metadata + OCR status.
#    Extends the SQL table with: confidence_scores JSONB
# ---------------------------------------------------------------------------

class Document(Base):
    """
    Represents an uploaded file and its OCR processing status.
    Maps to the 'document' table (design entity: OCRResult — metadata part).
    """
    __tablename__ = "document"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    utilisateur_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("utilisateur.id"), nullable=False
    )
    url_fichier: Mapped[str] = mapped_column(String(500), nullable=False)
    type_document: Mapped[str | None] = mapped_column(
        String(30)
    )  # 'mobile_money_screenshot' | 'carnet_page' | 'carte_identite'
    statut_ocr: Mapped[str] = mapped_column(
        String(20), default="en_attente"
    )  # 'en_attente' | 'traite' | 'erreur'
    ocr_texte_brut: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    # Added column: per-field confidence scores from OCR engine
    confidence_scores: Mapped[dict | None] = mapped_column(JsonColumn)

    # Relationships
    utilisateur: Mapped[Utilisateur] = relationship(
        "Utilisateur", back_populates="documents"
    )
    transactions: Mapped[list[Transaction]] = relationship(
        "Transaction",
        back_populates="document",
        cascade="all, delete-orphan",
    )


# ---------------------------------------------------------------------------
# 6. Transaction  (transaction)
#    Stores extracted rows from OCR.
#    Maps to the 'transaction' table (design entity: OCRResult — data rows).
# ---------------------------------------------------------------------------

class Transaction(Base):
    """
    A single financial transaction row extracted from a Document via OCR.
    Maps to the 'transaction' table.
    """
    __tablename__ = "transaction"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document.id", ondelete="CASCADE"), nullable=False
    )
    type_transaction: Mapped[str | None] = mapped_column(
        String(10)
    )  # 'entrée' | 'sortie'
    montant: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    devise: Mapped[str] = mapped_column(String(3), default="XAF")
    date_transaction: Mapped[datetime] = mapped_column(Date, nullable=False)
    contrepartie: Mapped[str | None] = mapped_column(String(100))
    note: Mapped[str | None] = mapped_column(Text)

    # Relationships
    document: Mapped[Document] = relationship(
        "Document", back_populates="transactions"
    )


# ---------------------------------------------------------------------------
# 7. Score  (score)
#    Extends the SQL table with: partial_score, factor_weights, computed_at
#    Retains full history (up to 10 per utilisateur).
#    Queries always fetch ORDER BY computed_at DESC LIMIT 1 for "current" score.
# ---------------------------------------------------------------------------

class Score(Base):
    """
    A credit score record for a Utilisateur (prospect).
    Full history is retained; the most recent score is fetched with
    ORDER BY computed_at DESC LIMIT 1.
    Maps to the 'score' table.
    """
    __tablename__ = "score"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    utilisateur_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("utilisateur.id"), nullable=False
    )
    valeur: Mapped[int] = mapped_column(Integer, nullable=False)  # 0–100
    profil_risque: Mapped[str | None] = mapped_column(
        String(20)
    )  # 'faible' | 'moyen' | 'élevé'
    raisons: Mapped[dict | None] = mapped_column(JsonColumn)
    calcule_le: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    # Added columns
    partial_score: Mapped[bool] = mapped_column(Boolean, default=False)
    factor_weights: Mapped[dict | None] = mapped_column(JsonColumn)
    computed_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    # Relationships
    utilisateur: Mapped[Utilisateur] = relationship(
        "Utilisateur", back_populates="scores"
    )
    offres: Mapped[list[Offre]] = relationship(
        "Offre", back_populates="score"
    )


# ---------------------------------------------------------------------------
# 8. Offre  (offre — kept as-is from DB_Script.sql)
# ---------------------------------------------------------------------------

class Offre(Base):
    __tablename__ = "offre"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    utilisateur_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("utilisateur.id"), nullable=False
    )
    score_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("score.id")
    )
    type_offre: Mapped[str] = mapped_column(String(50), nullable=False)
    montant_max: Mapped[float | None] = mapped_column(Numeric(12, 2))
    conditions: Mapped[str | None] = mapped_column(Text)
    statut: Mapped[str] = mapped_column(
        String(20), default="proposée"
    )  # 'proposée' | 'acceptée' | 'refusée' | 'expirée'
    cree_le: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    # Relationships
    utilisateur: Mapped[Utilisateur] = relationship(
        "Utilisateur", back_populates="offres"
    )
    score: Mapped[Score | None] = relationship(
        "Score", back_populates="offres"
    )


# ---------------------------------------------------------------------------
# 9. CoachingAdvice  (coaching_advice — NEW table)
# ---------------------------------------------------------------------------

class CoachingAdvice(Base):
    """
    Stores coaching advice items generated by CoachMboa for a prospect.
    New table — not in original DB_Script.sql.
    """
    __tablename__ = "coaching_advice"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    utilisateur_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("utilisateur.id"), nullable=False
    )
    advice_items: Mapped[list | None] = mapped_column(JsonColumn)
    language: Mapped[str] = mapped_column(String(10), default="fr")
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    # Relationships
    utilisateur: Mapped[Utilisateur] = relationship(
        "Utilisateur", back_populates="coaching_advices"
    )


# ---------------------------------------------------------------------------
# 10. Report  (report — NEW table)
#     Deleted (invalidated) when a new Document/Transaction or Score is linked
#     to the same utilisateur.  This is enforced at the service layer.
# ---------------------------------------------------------------------------

class Report(Base):
    """
    Auto-generated prospect summary report.
    New table — not in original DB_Script.sql.
    Invalidated (deleted) when new OCR data or a new Score is linked to the
    same utilisateur (service-layer responsibility).
    """
    __tablename__ = "report"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    utilisateur_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("utilisateur.id"), nullable=False
    )
    report_text: Mapped[str | None] = mapped_column(Text)
    generated_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    # Relationships
    utilisateur: Mapped[Utilisateur] = relationship(
        "Utilisateur", back_populates="reports"
    )


# ---------------------------------------------------------------------------
# 11. LexiFinanceLog  (lexi_finance_log — NEW table, NO foreign keys)
#     Standalone audit log — no FK to any other table.
# ---------------------------------------------------------------------------

class LexiFinanceLog(Base):
    """
    Audit log for every LexiFinance request.
    New table — not in original DB_Script.sql.
    Intentionally has NO foreign keys (standalone audit log).
    """
    __tablename__ = "lexi_finance_log"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    term: Mapped[str] = mapped_column(String(200), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False)
    used_fallback: Mapped[bool] = mapped_column(Boolean, default=False)
    response_latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)
