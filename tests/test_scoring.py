# tests/test_scoring.py
import pytest
from app.services.scoring_service import compute_score, classify_score, max_credit_amount

def test_score_with_ocr():
    r = compute_score("100 000 - 200 000 xaf", "commerçant", 4, 250_000)
    assert r.value > 0
    assert not r.partial_score
    assert abs(sum(r.factor_weights.values()) - 1.0) < 1e-6  # poids somment à 1

def test_score_without_ocr():
    r = compute_score("50 000 - 100 000 xaf", "agriculteur", 3, None)
    assert r.partial_score
    assert r.factor_weights["volume"] == 0.0
    assert abs(sum(r.factor_weights.values()) - 1.0) < 1e-6

def test_score_bounds():
    r = compute_score("plus de 500 000 xaf", "commerçant", 4, 800_000)
    assert 0 <= r.value <= 100

def test_classify():
    assert classify_score(75) == "Eligible"
    assert classify_score(55) == "Conditionally Eligible"
    assert classify_score(20) == "Not Eligible"

def test_unknown_activity():
    r = compute_score("100 000 - 200 000 xaf", "pilote de chasse", 4, None)
    assert r.value >= 0  # ne plante pas sur activité inconnue