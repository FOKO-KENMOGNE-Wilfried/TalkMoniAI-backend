"""
Unit tests for prospect_bot.py (ProspectBot qualification flow).

Tests cover:
- Language detection from user messages
- LLM extraction and qualification field parsing
- Completion of qualification (persistence + scoring)
- Fallback messages on LLM errors
- Advisor mode after qualification is complete
- Parsing of extraction responses (including JSON with markdown fences)
"""

import json
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.llm_service import LLMServiceError
from app.services.scoring_service import ScoringResult

# Import the module under test
from prospect_bot import (
    FALLBACK_MESSAGES,
    _advisor_response,
    _complete_qualification,
    _lang_name,
    _parse_extraction,
    handle_message,
)


# -----------------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------------

@pytest.fixture
def mock_db_session():
    """Create a mock async SQLAlchemy session."""
    session = AsyncMock(spec=AsyncSession)
    session.flush = AsyncMock()
    return session


@pytest.fixture
def mock_conversation():
    """Create a minimal mock Conversation object."""
    conv = MagicMock()
    conv.id = "conv-123"
    conv.language = None  # will be set during test
    conv.utilisateur_id = "user-123"
    return conv


@pytest.fixture
def mock_prospect():
    """Create a partially filled Utilisateur mock (incomplete qualification)."""
    prospect = MagicMock()
    prospect.id = "user-123"
    prospect.nom_complet = None
    prospect.activity_type = None
    prospect.income_range = None
    prospect.product_interest = None
    prospect.langue = None
    return prospect


@pytest.fixture
def mock_complete_prospect():
    """Create a Utilisateur mock that already has all qualification fields."""
    prospect = MagicMock()
    prospect.id = "user-456"
    prospect.nom_complet = "Jean Dupont"
    prospect.activity_type = "commerçant"
    prospect.income_range = "100 000 - 200 000"
    prospect.product_interest = "crédit"
    prospect.langue = "FR"
    return prospect


# -----------------------------------------------------------------------------
# Tests for helper functions
# -----------------------------------------------------------------------------

def test_parse_extraction_valid_json():
    """Test _parse_extraction with clean JSON."""
    response = '{"name": "Alice", "activity_type": "artisan", "income_range": "50 000 - 100 000", "product_interest": "épargne", "all_collected": true}'
    result = _parse_extraction(response)
    assert result["name"] == "Alice"
    assert result["activity_type"] == "artisan"
    assert result["all_collected"] is True


def test_parse_extraction_json_with_markdown():
    """Test _parse_extraction with markdown code fences."""
    response = '```json\n{"name": "Bob", "activity_type": "agriculteur", "all_collected": false}\n```'
    result = _parse_extraction(response)
    assert result["name"] == "Bob"
    assert result["activity_type"] == "agriculteur"
    assert result["all_collected"] is False


def test_parse_extraction_invalid_json():
    """Test _parse_extraction with invalid JSON."""
    response = "This is not JSON"
    result = _parse_extraction(response)
    assert result == {"all_collected": False}


def test_lang_name():
    """Test _lang_name mapping."""
    assert _lang_name("FR") == "French"
    assert _lang_name("EN") == "English"
    assert _lang_name("Pidgin") == "Cameroonian Pidgin"
    assert _lang_name("DE") == "French"  # default fallback


# -----------------------------------------------------------------------------
# Tests for _advisor_response
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_advisor_response_french():
    """Advisor response in French."""
    prospect = MagicMock()
    prospect.nom_complet = "Marie"
    response = await _advisor_response(prospect, "Bonjour", "FR")
    assert "Bonjour Marie" in response
    assert "profil est déjà complet" in response


@pytest.mark.asyncio
async def test_advisor_response_english():
    prospect = MagicMock()
    prospect.nom_complet = "John"
    response = await _advisor_response(prospect, "Hello", "EN")
    assert "Hello John" in response
    assert "profile is already complete" in response


@pytest.mark.asyncio
async def test_advisor_response_pidgin():
    prospect = MagicMock()
    prospect.nom_complet = "Peter"
    response = await _advisor_response(prospect, "How far?", "Pidgin")
    assert "Hello Peter" in response
    assert "don complete" in response


# -----------------------------------------------------------------------------
# Tests for _complete_qualification (persistence and scoring)
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_complete_qualification(mock_db_session, mock_conversation, mock_prospect):
    """Test that qualification data is persisted and a score is created."""
    fields = {
        "name": "Test User",
        "activity_type": "artisan",
        "income_range": "100 000 - 200 000",
        "product_interest": "crédit",
        "all_collected": True,
    }
    mock_conversation.language = "FR"
    mock_prospect.nom_complet = None  # initially None

    # Mock scoring result
    scoring_result = ScoringResult(
        value=650,
        partial_score=0.65,
        factor_weights={},
    )
    with patch("prospect_bot.compute_score", return_value=scoring_result) as mock_compute:
        await _complete_qualification(mock_conversation, mock_prospect, fields, mock_db_session)

        # Check prospect fields updated
        assert mock_prospect.nom_complet == "Test User"
        assert mock_prospect.activity_type == "artisan"
        assert mock_prospect.income_range == "100 000 - 200 000"
        assert mock_prospect.product_interest == "crédit"
        assert mock_prospect.langue == "FR"

        # Scoring called with correct args
        mock_compute.assert_called_once_with(
            income_range="100 000 - 200 000",
            activity_type="artisan",
            fields_answered=4,
            ocr_transaction_volume=None,
        )

        # Score record added to db
        added_score = mock_db_session.add.call_args[0][0]
        assert added_score.utilisateur_id == mock_prospect.id
        assert added_score.valeur == 650
        assert added_score.partial_score == 0.65
        assert added_score.calcule_le is not None
        assert mock_db_session.flush.await_count >= 1


# -----------------------------------------------------------------------------
# Tests for handle_message (main flow)
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_handle_message_language_detection():
    """Test language detection from user message (Requirement 2.2)."""
    # Prepare mocks
    mock_conv = MagicMock()
    mock_conv.id = "conv-1"
    mock_conv.language = None
    mock_conv.utilisateur_id = "user-1"

    mock_db = AsyncMock()
    # No existing messages
    mock_db.execute = AsyncMock()
    # Simulate empty result for messages
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_result
    # No prospect found
    prospect_result = MagicMock()
    prospect_result.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = prospect_result

    # Mock LLM service extraction and response
    extraction_response = '{"name": null, "activity_type": null, "income_range": null, "product_interest": null, "all_collected": false}'

    # We'll patch complete twice: one for extraction, one for generation
    async def fake_complete(prompt, system, max_tokens):
        if "extract" in prompt.lower():
            return extraction_response
        else:
            return "Quel est votre nom complet ?"

    with patch("prospect_bot.complete", side_effect=fake_complete):
        response = await handle_message(mock_conv, "Je parle français", mock_db)

    # Language should be set to FR
    assert mock_conv.language == "FR"
    # Should have asked for name (first field)
    assert "nom complet" in response or "Quel est votre nom" in response


@pytest.mark.asyncio
async def test_handle_message_extraction_all_fields_complete():
    """Test that when extraction returns all fields, qualification finishes and returns thank you."""
    mock_conv = MagicMock()
    mock_conv.id = "conv-2"
    mock_conv.language = "EN"
    mock_conv.utilisateur_id = "user-2"

    mock_db = AsyncMock()
    # No existing messages
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_result

    # Existing prospect (incomplete)
    prospect = MagicMock()
    prospect.id = "user-2"
    prospect.nom_complet = None
    prospect.activity_type = None
    prospect.income_range = None
    prospect.product_interest = None
    prospect.langue = None
    prospect_result = MagicMock()
    prospect_result.scalar_one_or_none.return_value = prospect
    mock_db.execute.return_value = prospect_result

    extraction_response = json.dumps({
        "name": "John Doe",
        "activity_type": "commerçant",
        "income_range": "200 000 - 500 000",
        "product_interest": "épargne",
        "all_collected": True,
    })

    with patch("prospect_bot.complete", return_value=extraction_response) as mock_complete, \
         patch("prospect_bot.compute_score") as mock_score:
        mock_score.return_value = ScoringResult(value=720, partial_score=0.72, factor_weights={})
        response = await handle_message(mock_conv, "My name is John Doe, I'm a trader, I earn 200k-500k, interested in savings", mock_db)

    # Should have completed qualification
    assert prospect.nom_complet == "John Doe"
    assert prospect.activity_type == "commerçant"
    assert prospect.income_range == "200 000 - 500 000"
    assert prospect.product_interest == "épargne"
    assert "Thank you" in response
    assert "calculating your credit score" in response

    # Extraction call occurred
    assert mock_complete.called


@pytest.mark.asyncio
async def test_handle_message_fallback_on_llm_extraction_error():
    """Test fallback message when LLM extraction fails (Requirement 2.6)."""
    mock_conv = MagicMock()
    mock_conv.id = "conv-3"
    mock_conv.language = "FR"
    mock_conv.utilisateur_id = "user-3"

    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_result
    # No prospect
    prospect_result = MagicMock()
    prospect_result.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = prospect_result

    # Simulate LLM error during extraction
    with patch("prospect_bot.complete", side_effect=LLMServiceError("Service unavailable")):
        response = await handle_message(mock_conv, "Bonjour", mock_db)

    assert response == FALLBACK_MESSAGES["FR"]
    # Language detection still works even on error
    assert mock_conv.language == "FR"


@pytest.mark.asyncio
async def test_handle_message_fallback_on_llm_generation_error():
    """Test fallback message when LLM response generation fails (extraction succeeded but generation fails)."""
    mock_conv = MagicMock()
    mock_conv.id = "conv-4"
    mock_conv.language = "EN"
    mock_conv.utilisateur_id = "user-4"

    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_result
    # No prospect
    prospect_result = MagicMock()
    prospect_result.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = prospect_result

    extraction_response = '{"name": null, "activity_type": null, "income_range": null, "product_interest": null, "all_collected": false}'

    # First call to complete (extraction) succeeds, second call (generation) fails
    async def fake_complete(prompt, system, max_tokens):
        if "extract" in prompt.lower():
            return extraction_response
        else:
            raise LLMServiceError("LLM timeout")

    with patch("prospect_bot.complete", side_effect=fake_complete):
        response = await handle_message(mock_conv, "Hello", mock_db)

    assert response == FALLBACK_MESSAGES["EN"]


@pytest.mark.asyncio
async def test_handle_message_advisor_mode_when_qualification_complete():
    """Test that after qualification is complete, advisor mode responds (does not ask for fields again)."""
    mock_conv = MagicMock()
    mock_conv.id = "conv-5"
    mock_conv.language = "FR"
    mock_conv.utilisateur_id = "user-5"

    # Prospect already fully qualified
    complete_prospect = MagicMock()
    complete_prospect.id = "user-5"
    complete_prospect.nom_complet = "Marie Claire"
    complete_prospect.activity_type = "artisan"
    complete_prospect.income_range = "100 000 - 200 000"
    complete_prospect.product_interest = "assurance"

    mock_db = AsyncMock()
    # Simulate existing messages
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_result
    # Prospect found
    prospect_result = MagicMock()
    prospect_result.scalar_one_or_none.return_value = complete_prospect
    mock_db.execute.return_value = prospect_result

    # Should not call LLM at all (bypass qualification flow)
    with patch("prospect_bot.complete") as mock_complete:
        response = await handle_message(mock_conv, "Quel est mon score ?", mock_db)

    assert mock_complete.call_count == 0
    assert "Bonjour Marie Claire" in response
    assert "profil est déjà complet" in response


@pytest.mark.asyncio
async def test_handle_message_language_pidgin_detection():
    """Test detection of Pidgin language."""
    mock_conv = MagicMock()
    mock_conv.id = "conv-6"
    mock_conv.language = None
    mock_conv.utilisateur_id = "user-6"

    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = []
    mock_db.execute.return_value = mock_result
    prospect_result = MagicMock()
    prospect_result.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = prospect_result

    extraction_response = '{"name": null, "activity_type": null, "income_range": null, "product_interest": null, "all_collected": false}'

    async def fake_complete(prompt, system, max_tokens):
        if "extract" in prompt.lower():
            return extraction_response
        else:
            return "Wetin be your name?"

    with patch("prospect_bot.complete", side_effect=fake_complete):
        response = await handle_message(mock_conv, "I dey speak pidgin", mock_db)

    assert mock_conv.language == "Pidgin"
    # Ensure response language is appropriate (we can't easily check content without parsing,
    # but system prompt language parameter should be set to "Cameroonian Pidgin")
    assert "Wetin be your name?" in response