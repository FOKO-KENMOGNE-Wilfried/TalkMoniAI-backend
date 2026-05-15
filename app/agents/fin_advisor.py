"""
FinAdvisor agent — three sub-features:
  - LexiFinance: explain financial terms
  - SmartScorer: score display and interpretation
  - CoachMboa: spending advice

Requirements: 5, 6, 7
"""

from __future__ import annotations

import json
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.llm_service import LLMServiceError, complete

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# LexiFinance
# ---------------------------------------------------------------------------

LEXI_SYSTEM = (
    "You are LexiFinance, a financial education assistant for FinaMboa in Cameroon. "
    "Explain financial terms in simple, accessible language. "
    "Be concise (2–4 sentences). Do not use jargon without explaining it."
)

LEXI_PROMPT_FR = (
    "Explique le terme financier '{term}' en français simple, "
    "adapté à quelqu'un qui n'a pas de formation financière au Cameroun."
)

LEXI_PROMPT_PIDGIN = (
    "Explain the financial term '{term}' in Cameroonian Pidgin English. "
    "Use everyday Pidgin vocabulary. Do not use formal French financial terms "
    "without giving a Pidgin equivalent or paraphrase."
)

FALLBACK_EXPLANATIONS: dict[str, dict[str, str]] = {
    "taux débiteur": {
        "FR": "Le taux débiteur est le pourcentage d'intérêt que vous payez sur un crédit accordé par une banque ou microfinance.",
        "Pidgin": "Taux débiteur na di percent weh you go pay for credit weh you take from bank or microfinance.",
    },
    "taux d'intérêt": {
        "FR": "Le taux d'intérêt est le coût de l'argent emprunté, exprimé en pourcentage annuel.",
        "Pidgin": "Taux d'intérêt na di price weh you go pay for borrow money, dem calculate am for year.",
    },
    "garantie": {
        "FR": "Une garantie est un bien ou un engagement que vous donnez à la banque pour sécuriser un prêt.",
        "Pidgin": "Garantie na something weh you go give bank as security before dem give you loan.",
    },
    "crédit": {
        "FR": "Un crédit est une somme d'argent que la banque vous prête et que vous remboursez avec des intérêts.",
        "Pidgin": "Crédit na money weh bank lend you, weh you go pay back small small with interest.",
    },
    "épargne": {
        "FR": "L'épargne est la partie de vos revenus que vous mettez de côté pour l'avenir.",
        "Pidgin": "Épargne na di money weh you keep from your income for future use.",
    },
    "assurance": {
        "FR": "L'assurance vous protège contre des risques financiers imprévus en échange d'une cotisation régulière.",
        "Pidgin": "Assurance na protection against unexpected financial problems. You pay small money every month, dem cover you if problem happen.",
    },
    "microfinance": {
        "FR": "La microfinance offre des services financiers (crédit, épargne) aux personnes à faibles revenus qui n'ont pas accès aux banques classiques.",
        "Pidgin": "Microfinance na financial services for people weh no get plenty money and no fit enter big bank.",
    },
}


async def explain_term(term: str, language: str, db: AsyncSession) -> dict:
    """
    Explain a financial term in FR or Pidgin.
    Returns dict with 'explanation' and 'fallback' keys.
    """
    prompt = LEXI_PROMPT_PIDGIN.format(term=term) if language == "Pidgin" else LEXI_PROMPT_FR.format(term=term)

    try:
        explanation = await complete(prompt=prompt, system=LEXI_SYSTEM, max_tokens=256)
        return {"explanation": explanation, "fallback": False}
    except LLMServiceError as exc:
        logger.error(
            "LexiFinance LLM failed for term='%s' language='%s': %s",
            term, language, exc,
        )
        fallback_text = _get_fallback_explanation(term, language)
        return {"explanation": fallback_text, "fallback": True}


def _get_fallback_explanation(term: str, language: str) -> str:
    key = term.strip().lower()
    entry = FALLBACK_EXPLANATIONS.get(key)
    if entry:
        return entry.get(language, entry.get("FR", f"Explication non disponible pour '{term}'."))
    return f"Explication non disponible pour le terme '{term}'."


# ---------------------------------------------------------------------------
# CoachMboa
# ---------------------------------------------------------------------------

COACH_SYSTEM = (
    "You are CoachMboa, a financial coaching assistant for FinaMboa in Cameroon. "
    "Provide practical, actionable spending and saving advice tailored to the prospect's profile. "
    "Return a JSON array of 2 to 4 advice objects, each with 'title' (short, ≤10 words) "
    "and 'body' (1–2 sentences). All titles must be distinct. "
    "Return ONLY valid JSON array, no markdown."
)

COACH_PROMPT = (
    "Generate personalised financial coaching advice for a prospect with the following profile:\n"
    "- Activity type: {activity_type}\n"
    "- Monthly income range: {income_range}\n"
    "- Credit score: {score_value}/100\n"
    "- Language: {language}\n\n"
    "Return 2–4 advice items as a JSON array with 'title' and 'body' keys. "
    "Write in {language_name}."
)

FALLBACK_ADVICE: dict[str, dict[str, list[dict]]] = {
    "commerçant": {
        "FR": [
            {"title": "Séparez vos finances personnelles et professionnelles", "body": "Ouvrez un compte dédié à votre activité commerciale pour mieux suivre vos revenus et dépenses."},
            {"title": "Constituez un fonds de roulement", "body": "Gardez l'équivalent de 2 semaines de stock en réserve pour éviter les ruptures."},
        ],
        "EN": [
            {"title": "Separate personal and business finances", "body": "Open a dedicated account for your business to better track income and expenses."},
            {"title": "Build a working capital reserve", "body": "Keep the equivalent of 2 weeks of stock in reserve to avoid shortages."},
        ],
        "Pidgin": [
            {"title": "Separate your personal and business money", "body": "Open different account for your business so you fit track your money well."},
            {"title": "Keep reserve money for your business", "body": "Always keep money for 2 weeks stock so your business no go stop."},
        ],
    },
}

_DEFAULT_ADVICE: dict[str, list[dict]] = {
    "FR": [
        {"title": "Épargnez régulièrement", "body": "Mettez de côté au moins 10 % de vos revenus mensuels dès réception."},
        {"title": "Suivez vos dépenses", "body": "Notez toutes vos dépenses quotidiennes pour identifier les postes à réduire."},
    ],
    "EN": [
        {"title": "Save regularly", "body": "Set aside at least 10% of your monthly income as soon as you receive it."},
        {"title": "Track your expenses", "body": "Record all daily expenses to identify areas where you can cut back."},
    ],
    "Pidgin": [
        {"title": "Save money every month", "body": "Put aside 10% of your money every time you receive income."},
        {"title": "Track your spending", "body": "Write down everything weh you spend money on every day."},
    ],
}


async def get_coaching_advice(
    prospect,
    score_value: int | None,
    language: str,
    db: AsyncSession,
) -> list:
    """
    Generate 2–4 coaching advice items for a prospect.
    Returns a list of AdviceItem-compatible dicts.
    """
    from app.routers.advisor import AdviceItem

    lang_name = {"FR": "French", "EN": "English", "Pidgin": "Cameroonian Pidgin"}.get(language, "French")

    prompt = COACH_PROMPT.format(
        activity_type=prospect.activity_type or "autre",
        income_range=prospect.income_range or "inconnu",
        score_value=score_value if score_value is not None else "N/A",
        language=language,
        language_name=lang_name,
    )

    try:
        raw = await complete(prompt=prompt, system=COACH_SYSTEM, max_tokens=512)
        items = _parse_advice_json(raw)
        if items and 2 <= len(items) <= 4:
            return [AdviceItem(title=i["title"], body=i["body"]) for i in items]
    except LLMServiceError as exc:
        logger.error(
            "CoachMboa LLM failed for prospect %s: %s",
            getattr(prospect, "id", "unknown"),
            exc,
        )

    # Fallback
    activity = (prospect.activity_type or "").lower()
    fallback_by_activity = FALLBACK_ADVICE.get(activity, {})
    fallback_items = fallback_by_activity.get(language) or _DEFAULT_ADVICE.get(language, _DEFAULT_ADVICE["FR"])
    return [AdviceItem(title=i["title"], body=i["body"]) for i in fallback_items]


def _parse_advice_json(raw: str) -> list[dict] | None:
    """Parse LLM JSON response for advice items."""
    try:
        text = raw.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        data = json.loads(text)
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and "advice_items" in data:
            return data["advice_items"]
    except (json.JSONDecodeError, IndexError):
        pass
    return None
