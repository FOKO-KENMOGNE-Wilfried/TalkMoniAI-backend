"""
Scoring Service — pure function, no I/O.

Computes a preliminary credit score (0–100) from prospect data.

Default weights (sum = 1.0):
  w_income   = 0.35  (≥ 0.30)
  w_volume   = 0.25  (≥ 0.25 when OCR present, 0.0 when absent)
  w_activity = 0.20  (≥ 0.20)
  w_fields   = 0.10  (≥ 0.10)
  w_bonus    = 0.10  (remainder)

When OCR data is absent (partial_score=True):
  w_volume = 0.0, remaining 0.25 redistributed proportionally to other factors.

Requirements: 4.2, 4.3, 4.6
"""

from __future__ import annotations

from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Lookup tables
# ---------------------------------------------------------------------------

# Income range → normalised score (0.0 – 1.0)
INCOME_SCORES: dict[str, float] = {
    "moins de 50 000": 0.10,
    "50 000 - 100 000": 0.25,
    "100 000 - 200 000": 0.45,
    "200 000 - 500 000": 0.65,
    "500 000 - 1 000 000": 0.80,
    "plus de 1 000 000": 1.00,
    # English variants
    "less than 50000": 0.10,
    "50000 - 100000": 0.25,
    "100000 - 200000": 0.45,
    "200000 - 500000": 0.65,
    "500000 - 1000000": 0.80,
    "more than 1000000": 1.00,
}

# Activity type → normalised score (0.0 – 1.0)
ACTIVITY_SCORES: dict[str, float] = {
    "salarié informel": 0.70,
    "commerçant": 0.65,
    "gestionnaire de tontine": 0.60,
    "artisan": 0.55,
    "agriculteur": 0.50,
    "autre": 0.40,
    # English variants
    "informal employee": 0.70,
    "trader": 0.65,
    "tontine manager": 0.60,
    "craftsman": 0.55,
    "farmer": 0.50,
    "other": 0.40,
}

# Default weights
_W_INCOME = 0.35
_W_VOLUME = 0.25
_W_ACTIVITY = 0.20
_W_FIELDS = 0.10
_W_BONUS = 0.10


@dataclass
class ScoringResult:
    value: int                    # 0–100 integer
    partial_score: bool           # True when OCR data was absent
    factor_weights: dict[str, float]


def compute_score(
    income_range: str | None,
    activity_type: str | None,
    fields_answered: int,
    ocr_transaction_volume: float | None,
) -> ScoringResult:
    """
    Compute a credit score from prospect inputs.

    Parameters
    ----------
    income_range : str | None
        Declared monthly income bracket (matched case-insensitively).
    activity_type : str | None
        Prospect's economic activity (matched case-insensitively).
    fields_answered : int
        Number of qualification fields answered (0–4).
    ocr_transaction_volume : float | None
        Total transaction volume extracted from OCR (XAF).
        Pass None when no OCR data is available.

    Returns
    -------
    ScoringResult
        value (0–100), partial_score flag, factor_weights dict.
    """
    partial = ocr_transaction_volume is None

    # --- Normalised sub-scores (0.0 – 1.0) ---
    income_key = (income_range or "").strip().lower()
    income_score = INCOME_SCORES.get(income_key, 0.30)  # default mid-low

    activity_key = (activity_type or "").strip().lower()
    activity_score = ACTIVITY_SCORES.get(activity_key, 0.40)  # default "autre"

    fields_score = min(fields_answered, 4) / 4.0

    # Volume score: normalise against a reference of 500 000 XAF/month
    if not partial:
        volume_score = min(ocr_transaction_volume / 500_000.0, 1.0)
    else:
        volume_score = 0.0

    bonus_score = 0.5  # fixed mid-range bonus

    # --- Weights ---
    if partial:
        # Redistribute w_volume (0.25) proportionally to the other four factors
        # Base weights without volume: income=0.35, activity=0.20, fields=0.10, bonus=0.10 → sum=0.75
        total_base = _W_INCOME + _W_ACTIVITY + _W_FIELDS + _W_BONUS  # 0.75
        factor = 1.0 / total_base  # scale so they sum to 1.0
        w_income = round(_W_INCOME * factor, 10)
        w_activity = round(_W_ACTIVITY * factor, 10)
        w_fields = round(_W_FIELDS * factor, 10)
        w_bonus = round(1.0 - w_income - w_activity - w_fields, 10)  # absorb rounding
        w_volume = 0.0
    else:
        w_income = _W_INCOME
        w_volume = _W_VOLUME
        w_activity = _W_ACTIVITY
        w_fields = _W_FIELDS
        w_bonus = _W_BONUS

    raw = (
        w_income * income_score
        + w_volume * volume_score
        + w_activity * activity_score
        + w_fields * fields_score
        + w_bonus * bonus_score
    )

    value = max(0, min(100, round(raw * 100)))

    factor_weights = {
        "income": w_income,
        "transaction_volume": w_volume,
        "activity": w_activity,
        "fields_answered": w_fields,
        "bonus": w_bonus,
    }

    return ScoringResult(value=value, partial_score=partial, factor_weights=factor_weights)
