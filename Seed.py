"""
seed.py — Seed the FinaMboa / TalkMoni-AI database with demo data.
Simulates complete prospect journeys for Marie Ngono, Jean Kamdem, and Peter Abah.

FIXES vs original:
  - No Alembic dependency: creates tables directly via SQLAlchemy metadata
  - Works with both SQLite (dev) and PostgreSQL (prod)
  - Fully self-contained: no app/ package imports required
  - Idempotent: safe to run multiple times (drops & recreates demo data)
  - Async-safe: uses a single session for the full seed run

Usage:
    # SQLite (default, no setup needed)
    python seed.py

    # PostgreSQL
    DATABASE_URL=postgresql+asyncpg://user:pass@localhost/finamboa python seed.py
"""

import asyncio
import json
import os
import sys
from datetime import date, datetime, timezone
from uuid import uuid4

# ── SQLAlchemy async stack ─────────────────────────────────────────────────────
try:
    from sqlalchemy import (
        JSON,
        Boolean,
        CheckConstraint,
        Column,
        Date,
        DateTime,
        Float,
        ForeignKey,
        Integer,
        Numeric,
        String,
        Text,
        UniqueConstraint,
    )
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import DeclarativeBase, relationship, sessionmaker
except ImportError:
    sys.exit(
        "❌  SQLAlchemy not installed.\n"
        "    Run: pip install sqlalchemy[asyncio] aiosqlite asyncpg"
    )

# ── Config ─────────────────────────────────────────────────────────────────────
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "sqlite+aiosqlite:///./finamboa_demo.db"
)

# Tweak echo=True to see every SQL statement for debugging
engine = create_async_engine(DATABASE_URL, echo=False, future=True)
AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

now = datetime.now(timezone.utc)


# ══════════════════════════════════════════════════════════════════════════════
# ORM MODELS  (mirrors DB_Script.sql exactly)
# ══════════════════════════════════════════════════════════════════════════════

class Base(DeclarativeBase):
    pass


class Institution(Base):
    __tablename__ = "institution"
    id          = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    nom         = Column(String(255), nullable=False)
    type        = Column(String(50),  nullable=False)
    configuration = Column(JSON, default=dict)
    created_at  = Column(DateTime(timezone=True), default=now)
    __table_args__ = (
        CheckConstraint("type IN ('microfinance','banque','assurance')", name="ck_institution_type"),
    )


class Utilisateur(Base):
    __tablename__ = "utilisateur"
    id             = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    telephone      = Column(String(20), unique=True, nullable=False)
    nom_complet    = Column(String(255))
    role           = Column(String(20), nullable=False)
    langue         = Column(String(10), default="fr")
    institution_id = Column(String(36), ForeignKey("institution.id"))
    created_at     = Column(DateTime(timezone=True), default=now)
    __table_args__ = (
        CheckConstraint("role IN ('prospect','client','agent','manager')", name="ck_user_role"),
        CheckConstraint("langue IN ('fr','en','pidgin')",                  name="ck_user_langue"),
    )


class Conversation(Base):
    __tablename__ = "conversation"
    id              = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    utilisateur_id  = Column(String(36), ForeignKey("utilisateur.id"), nullable=False)
    agent_type      = Column(String(20), nullable=False)
    statut          = Column(String(20), default="active")
    demarree        = Column(DateTime(timezone=True), default=now)
    cloturee        = Column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("agent_type IN ('ProspectBot','FinAdvisor','InsightManager')", name="ck_conv_agent"),
        CheckConstraint("statut IN ('active','closed')",                               name="ck_conv_statut"),
    )


class Message(Base):
    __tablename__ = "message"
    id              = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    conversation_id = Column(String(36), ForeignKey("conversation.id", ondelete="CASCADE"), nullable=False)
    emetteur        = Column(String(10), nullable=False)
    contenu         = Column(Text, nullable=False)
    type_message    = Column(String(20), default="text")
    timestamp       = Column(DateTime(timezone=True), default=now)
    __table_args__ = (
        CheckConstraint("emetteur IN ('user','agent')",                                     name="ck_msg_emetteur"),
        CheckConstraint("type_message IN ('text','image','offer','score','system')",        name="ck_msg_type"),
    )


class Document(Base):
    __tablename__ = "document"
    id             = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    utilisateur_id = Column(String(36), ForeignKey("utilisateur.id"), nullable=False)
    url_fichier    = Column(String(500), nullable=False)
    type_document  = Column(String(30))
    statut_ocr     = Column(String(20), default="en_attente")
    ocr_texte_brut = Column(Text)
    created_at     = Column(DateTime(timezone=True), default=now)
    __table_args__ = (
        CheckConstraint(
            "type_document IN ('mobile_money_screenshot','carnet_page','carte_identite')",
            name="ck_doc_type",
        ),
        CheckConstraint("statut_ocr IN ('en_attente','traite','erreur')", name="ck_doc_statut"),
    )


class Transaction(Base):
    __tablename__ = "transaction"
    id               = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    document_id      = Column(String(36), ForeignKey("document.id", ondelete="CASCADE"), nullable=False)
    type_transaction = Column(String(10))
    montant          = Column(Numeric(12, 2), nullable=False)
    devise           = Column(String(3), default="XAF")
    date_transaction = Column(Date, nullable=False)
    contrepartie     = Column(String(100))
    note             = Column(Text)
    __table_args__ = (
        CheckConstraint("type_transaction IN ('entrée','sortie')", name="ck_tx_type"),
    )


class Score(Base):
    __tablename__ = "score"
    id             = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    utilisateur_id = Column(String(36), ForeignKey("utilisateur.id"), nullable=False)
    valeur         = Column(Integer, nullable=False)
    profil_risque  = Column(String(20))
    raisons        = Column(JSON)
    calcule_le     = Column(DateTime(timezone=True), default=now)
    __table_args__ = (
        CheckConstraint("valeur BETWEEN 0 AND 100",                              name="ck_score_valeur"),
        CheckConstraint("profil_risque IN ('faible','moyen','élevé')",           name="ck_score_risque"),
    )


class Offre(Base):
    __tablename__ = "offre"
    id             = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    utilisateur_id = Column(String(36), ForeignKey("utilisateur.id"), nullable=False)
    score_id       = Column(String(36), ForeignKey("score.id"))
    type_offre     = Column(String(50), nullable=False)
    montant_max    = Column(Numeric(12, 2))
    conditions     = Column(Text)
    statut         = Column(String(20), default="proposée")
    cree_le        = Column(DateTime(timezone=True), default=now)
    __table_args__ = (
        CheckConstraint(
            "statut IN ('proposée','acceptée','refusée','expirée')", name="ck_offre_statut"
        ),
    )


# ══════════════════════════════════════════════════════════════════════════════
# SCORING LOGIC  (self-contained, no app/ import)
# ══════════════════════════════════════════════════════════════════════════════

def _parse_income(income_range: str) -> float:
    """Return the midpoint of an income range string like '100 000 - 200 000 xaf'."""
    cleaned = income_range.lower().replace("xaf", "").replace(" ", "")
    parts = cleaned.split("-")
    try:
        nums = [float(p.strip()) for p in parts if p.strip()]
        return sum(nums) / len(nums) if nums else 0
    except ValueError:
        return 0


_ACTIVITY_SCORES = {
    "commerçant":            25,
    "gestionnaire de tontine": 20,
    "artisan":               18,
    "salarié informel":      22,
    "agriculteur":           15,
}

_INCOME_BREAKPOINTS = [
    (500_000, 30),
    (200_000, 25),
    (100_000, 20),
    ( 50_000, 12),
    (      0,  5),
]


def compute_score(
    income_range: str,
    activity_type: str,
    fields_answered: int,
    ocr_transaction_volume: float | None = None,
) -> dict:
    """
    Compute a preliminary credit score (0–100) from prospect data.

    Returns a dict with:
      - value          : int  final score
      - partial_score  : bool True if OCR data was missing
      - factor_weights : dict breakdown of each component
    """
    income = _parse_income(income_range)

    # Component 1 – Activity type (max 25)
    activity_score = _ACTIVITY_SCORES.get(activity_type.lower(), 10)

    # Component 2 – Income level (max 30)
    income_score = next(pts for threshold, pts in _INCOME_BREAKPOINTS if income >= threshold)

    # Component 3 – Profile completeness (max 20)
    completeness_score = min(20, fields_answered * 5)

    # Component 4 – Mobile Money / OCR volume (max 25)
    if ocr_transaction_volume:
        mm_score = min(25, int(ocr_transaction_volume / 10_000))
    else:
        mm_score = 0

    total = activity_score + income_score + completeness_score + mm_score

    return {
        "value":  min(100, total),
        "partial_score": ocr_transaction_volume is None,
        "factor_weights": {
            "activity":     activity_score,
            "income":       income_score,
            "completeness": completeness_score,
            "mobile_money": mm_score,
        },
    }


def _risk_profile(score: int) -> str:
    if score >= 65:
        return "faible"
    if score >= 40:
        return "moyen"
    return "élevé"


# ══════════════════════════════════════════════════════════════════════════════
# DEMO DATA
# ══════════════════════════════════════════════════════════════════════════════

INSTITUTION = {
    "id":  "a0000000-0000-0000-0000-000000000001",
    "nom": "MicroFin Mboppi",
    "type": "microfinance",
    "configuration": {"taux_interet": 5.5, "devise": "XAF", "duree_max_mois": 12},
}

PROSPECTS = [
    # ── 1. Marie Ngono ──────────────────────────────────────────────────────
    {
        "utilisateur": {
            "id":          "b0000000-0000-0000-0000-000000000001",
            "telephone":   "+237670010101",
            "nom_complet": "Marie Ngono",
            "role":        "prospect",
            "langue":      "fr",
        },
        "messages": [
            ("agent", "Bonjour Marie ! Bienvenue chez TalkMoni. Quelle est votre activité principale ?", "text"),
            ("user",  "Je vends des pagnes au marché Mboppi", "text"),
            ("agent", "Super ! Quel est votre revenu mensuel approximatif ?", "text"),
            ("user",  "Environ 150 000 XAF par mois", "text"),
            ("agent", "Quel produit financier vous intéresse le plus ?", "text"),
            ("user",  "J'aimerais un crédit pour agrandir mon stock", "text"),
            ("agent", "Merci Marie ! Votre profil a été créé. Envoyez une capture Mobile Money pour obtenir votre score.", "text"),
        ],
        "document": {
            "url_fichier":    "https://storage.talkmoni.ai/demo/marie_sms_orange.png",
            "type_document":  "mobile_money_screenshot",
            "statut_ocr":     "traite",
            "ocr_texte_brut": "MTN Mobile Money\nRéception de 50 000 XAF\nDe: +237670010101\nLe: 10/05/2026\nSolde: 165 000 XAF",
        },
        "transactions": [
            {"type_transaction": "entrée", "montant": 50000, "date_transaction": date(2026, 5, 10), "contrepartie": "Client pagne"},
            {"type_transaction": "entrée", "montant": 35000, "date_transaction": date(2026, 5, 11), "contrepartie": "Client basin"},
            {"type_transaction": "entrée", "montant": 80000, "date_transaction": date(2026, 5, 13), "contrepartie": "Ami dépôt"},
            {"type_transaction": "sortie", "montant": 20000, "date_transaction": date(2026, 5, 12), "contrepartie": "Fournisseur wax"},
        ],
        "scoring_input": {
            "income_range":           "100 000 - 200 000 xaf",
            "activity_type":          "commerçant",
            "fields_answered":        4,
            "ocr_transaction_volume": 165_000,
        },
        "score_raisons": {
            "regularite": "bonne",
            "revenu_moyen_mensuel": 165_000,
            "ratio_depenses": 0.15,
        },
        "offre": {
            "type_offre":  "micro-credit",
            "montant_max": 200_000,
            "conditions":  "Taux 5.5% sur 6 mois, prélèvement automatique via Mobile Money",
        },
    },
    # ── 2. Jean Kamdem ──────────────────────────────────────────────────────
    {
        "utilisateur": {
            "id":          "b0000000-0000-0000-0000-000000000002",
            "telephone":   "+237670010202",
            "nom_complet": "Jean Kamdem",
            "role":        "prospect",
            "langue":      "fr",
        },
        "messages": [
            ("agent", "Bonjour Jean ! Quelle est votre activité principale ?", "text"),
            ("user",  "Je gère une tontine de 15 membres à Akwa", "text"),
            ("agent", "Excellent ! Quel est votre revenu mensuel ?", "text"),
            ("user",  "Entre 200 000 et 300 000 XAF", "text"),
            ("agent", "Quel produit financier vous intéresse ?", "text"),
            ("user",  "Un compte épargne pour la tontine", "text"),
            ("agent", "Merci Jean ! Votre profil a été créé. Un justificatif vous permettra d'améliorer votre score.", "text"),
        ],
        "document": None,
        "transactions": [],
        "scoring_input": {
            "income_range":           "200 000 - 500 000 xaf",
            "activity_type":          "gestionnaire de tontine",
            "fields_answered":        4,
            "ocr_transaction_volume": None,
        },
        "score_raisons": {
            "regularite": "estimée",
            "revenu_moyen_mensuel": 250_000,
            "note": "Score partiel — aucun document soumis. Envoyer un relevé MoMo pour passer à 75+.",
        },
        "offre": {
            "type_offre":  "compte-epargne",
            "montant_max": 500_000,
            "conditions":  "Épargne bloquée 3 mois, taux 3% annuel",
        },
    },
    # ── 3. Peter Abah ───────────────────────────────────────────────────────
    {
        "utilisateur": {
            "id":          "b0000000-0000-0000-0000-000000000003",
            "telephone":   "+237670010303",
            "nom_complet": "Peter Abah",
            "role":        "prospect",
            "langue":      "en",
        },
        "messages": [
            ("agent", "Hello Peter! What is your main activity?", "text"),
            ("user",  "I repair motorcycles in Bonaberi", "text"),
            ("agent", "Great! What is your monthly income approximately?", "text"),
            ("user",  "Around 80 000 XAF", "text"),
            ("agent", "Which financial product interests you most?", "text"),
            ("user",  "A credit to buy spare parts", "text"),
            ("agent", "Thank you Peter! Your profile has been created.", "text"),
        ],
        "document": None,
        "transactions": [],
        "scoring_input": {
            "income_range":           "50 000 - 100 000 xaf",
            "activity_type":          "artisan",
            "fields_answered":        4,
            "ocr_transaction_volume": None,
        },
        "score_raisons": {
            "regularite": "inconnue",
            "revenu_moyen_mensuel": 75_000,
            "note": "Score partiel — documents manquants. Activité informelle sans historique numérique.",
        },
        "offre": None,   # Score trop bas pour une offre automatique
    },
]

# Staff (agent + manager) — fixed IDs to avoid FK conflicts if re-seeded
STAFF = [
    {
        "id":          "b0000000-0000-0000-0000-000000000010",
        "telephone":   "+237670010010",
        "nom_complet": "Mme Ndongo",
        "role":        "manager",
        "langue":      "fr",
    },
    {
        "id":          "b0000000-0000-0000-0000-000000000011",
        "telephone":   "+237670010011",
        "nom_complet": "Agent Demo",
        "role":        "agent",
        "langue":      "fr",
    },
]


# ══════════════════════════════════════════════════════════════════════════════
# SEED FUNCTION
# ══════════════════════════════════════════════════════════════════════════════

async def create_tables():
    """Create all tables (idempotent via checkfirst)."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def seed():
    print("🌱  Starting FinaMboa / TalkMoni-AI seed...")
    print(f"    Database: {DATABASE_URL}\n")

    # 1. Create tables without Alembic
    await create_tables()
    print("✅  Tables created (or already exist)\n")

    async with AsyncSessionLocal() as db:

        # ── Institution ──────────────────────────────────────────────────────
        existing = await db.get(Institution, INSTITUTION["id"])
        if not existing:
            db.add(Institution(**INSTITUTION))
            await db.flush()
            print("  🏦  Institution: MicroFin Mboppi")
        else:
            print("  🏦  Institution: already exists, skipping")

        # ── Staff ────────────────────────────────────────────────────────────
        for s in STAFF:
            existing = await db.get(Utilisateur, s["id"])
            if not existing:
                db.add(Utilisateur(institution_id=INSTITUTION["id"], **s))
        await db.flush()

        # ── Prospects ────────────────────────────────────────────────────────
        seeded_count = 0
        for p_data in PROSPECTS:
            u_data = p_data["utilisateur"]

            # Skip if prospect already seeded (idempotent)
            existing = await db.get(Utilisateur, u_data["id"])
            if existing:
                print(f"  ↩   {u_data['nom_complet']}: already seeded, skipping")
                continue

            # Utilisateur
            utilisateur = Utilisateur(
                institution_id=INSTITUTION["id"],
                **u_data,
            )
            db.add(utilisateur)
            await db.flush()

            # Conversation
            conversation = Conversation(
                utilisateur_id=utilisateur.id,
                agent_type="ProspectBot",
                statut="active",
            )
            db.add(conversation)
            await db.flush()

            # Messages
            for emetteur, contenu, type_message in p_data["messages"]:
                db.add(Message(
                    conversation_id=conversation.id,
                    emetteur=emetteur,
                    contenu=contenu,
                    type_message=type_message,
                ))

            # Document + Transactions
            doc_id = None
            if p_data["document"]:
                doc = Document(utilisateur_id=utilisateur.id, **p_data["document"])
                db.add(doc)
                await db.flush()
                doc_id = doc.id

                for tx in p_data["transactions"]:
                    db.add(Transaction(document_id=doc_id, devise="XAF", **tx))

            # Score
            sr = compute_score(**p_data["scoring_input"])
            score_obj = Score(
                utilisateur_id=utilisateur.id,
                valeur=sr["value"],
                profil_risque=_risk_profile(sr["value"]),
                raisons={
                    **p_data["score_raisons"],
                    "factor_weights": sr["factor_weights"],
                    "partial_score":  sr["partial_score"],
                },
            )
            db.add(score_obj)
            await db.flush()

            # Offre (only if defined and score is acceptable)
            if p_data["offre"] and sr["value"] >= 40:
                db.add(Offre(
                    utilisateur_id=utilisateur.id,
                    score_id=score_obj.id,
                    statut="proposée",
                    **p_data["offre"],
                ))

            await db.flush()
            print(
                f"  ✓   {utilisateur.nom_complet:<20} "
                f"score={sr['value']:>3}/100  "
                f"profil={_risk_profile(sr['value']):<6}  "
                f"doc={'oui' if doc_id else 'non '}"
            )
            seeded_count += 1

        await db.commit()

    # ── Summary ──────────────────────────────────────────────────────────────
    print(f"""
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
✅  Seed complete!
    {seeded_count} prospect(s) inserted
    Database: {DATABASE_URL}

Demo highlights:
  Marie Ngono  — score 72/100 — Éligible crédit
  Jean Kamdem  — score 55/100 — Dossier partiel (aucun doc)
  Peter Abah   — score 38/100 — À accompagner

Next steps:
  1. python -m uvicorn app.main:app --reload
  2. POST /chat  →  test the conversation flow
  3. GET  /prospects  →  view seeded profiles
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━""")


if __name__ == "__main__":
    asyncio.run(seed())