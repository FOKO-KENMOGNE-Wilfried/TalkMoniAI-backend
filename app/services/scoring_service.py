"""
Credit scoring service — pure function, no DB or LLM dependency.
Weights: income 0.35, volume 0.25, activity 0.20, fields 0.10, bonus 0.10.
When OCR unavailable: w_volume=0.0, redistributed proportionally.
"""

from dataclasses import dataclass, field


INCOME_SCORES: dict[str, int] = {
    "moins de 50 000 xaf": 10,
    "50 000 - 100 000 xaf": 30,
    "100 000 - 200 000 xaf": 55,
    "200 000 - 500 000 xaf": 75,
    "plus de 500 000 xaf": 95,
}

ACTIVITY_SCORES: dict[str, int] = {
    "commerçant": 80,
    "gestionnaire de tontine": 70,
    "agriculteur": 60,
    "artisan": 65,
    "salarié informel": 75,
    "autre": 40,
}

DEFAULT_WEIGHTS = {
    "income": 0.35,
    "volume": 0.25,
    "activity": 0.20,
    "fields": 0.10,
    "bonus": 0.10,
}


@dataclass
class ScoringResult:
    value: int
    partial_score: bool
    factor_weights: dict
    factor_scores: dict = field(default_factory=dict)


def _normalise_volume(volume_xaf: float) -> int:
    """Map transaction volume in XAF to 0-100."""
    if volume_xaf <= 0:
        return 0
    if volume_xaf < 50_000:
        return 20
    if volume_xaf < 150_000:
        return 45
    if volume_xaf < 300_000:
        return 65
    if volume_xaf < 600_000:
        return 80
    return 95


def compute_score(
    income_range: str | None,
    activity_type: str | None,
    fields_answered: int,
    ocr_transaction_volume: float | None = None,
) -> ScoringResult:
    """
    Compute a credit score (0-100 int).

    Parameters
    ----------
    income_range : declared monthly income bracket (string key)
    activity_type : prospect's activity (string key)
    fields_answered : number of qualification fields collected (0-4)
    ocr_transaction_volume : total incoming volume from OCR, or None if absent
    """
    partial = ocr_transaction_volume is None

    # Raw factor scores (0-100)
    s_income = INCOME_SCORES.get((income_range or "").lower().strip(), 20)
    s_activity = ACTIVITY_SCORES.get((activity_type or "").lower().strip(), 30)
    s_fields = min(100, int((fields_answered / 4) * 100))
    s_volume = _normalise_volume(ocr_transaction_volume or 0) if not partial else 0

    # Weights
    w = DEFAULT_WEIGHTS.copy()
    if partial:
        # Redistribute volume weight proportionally to the other 3 factors
        extra = w["volume"]
        total_others = w["income"] + w["activity"] + w["fields"] + w["bonus"]
        for k in ("income", "activity", "fields", "bonus"):
            w[k] += extra * (w[k] / total_others)
        w["volume"] = 0.0

    # Weighted sum
    raw = (
        s_income * w["income"]
        + s_volume * w["volume"]
        + s_activity * w["activity"]
        + s_fields * w["fields"]
        # bonus: small fixed boost for submitting OCR
        + (10 if not partial else 0) * w["bonus"]
    )

    value = max(0, min(100, round(raw)))

    return ScoringResult(
        value=value,
        partial_score=partial,
        factor_weights={k: round(v, 6) for k, v in w.items()},
        factor_scores={
            "income": s_income,
            "volume": s_volume,
            "activity": s_activity,
            "fields": s_fields,
        },
    )


def classify_score(value: int) -> str:
    if value >= 70:
        return "Eligible"
    if value >= 40:
        return "Conditionally Eligible"
    return "Not Eligible"


def max_credit_amount(value: int) -> int:
    """Return maximum credit in XAF for Eligible prospects."""
    if value >= 90:
        return 500_000
    if value >= 80:
        return 350_000
    return 200_000
