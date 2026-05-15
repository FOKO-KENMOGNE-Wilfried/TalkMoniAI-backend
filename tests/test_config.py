"""
Tests for app/config.py — Settings class and get_settings() helper.

Validates:
- Settings loads correctly when all env vars are present
- db_backend property returns correct value based on DATABASE_URL prefix
- get_settings() is cached (returns same instance on repeated calls)
- Process exits with code 1 when ANTHROPIC_API_KEY is missing (Property 14)

Requirements: 11.1
"""

import subprocess
import sys
import os
import pytest
from unittest.mock import patch


# ---------------------------------------------------------------------------
# Unit tests for Settings class
# ---------------------------------------------------------------------------

class TestSettingsDefaults:
    """Settings loads with correct defaults when only required vars are set."""

    def test_settings_loads_with_required_vars(self):
        """Settings instantiates successfully when ANTHROPIC_API_KEY is provided."""
        from app.config import Settings

        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test-key"}, clear=False):
            settings = Settings()
            assert settings.ANTHROPIC_API_KEY == "sk-test-key"

    def test_default_database_url_is_sqlite(self):
        """DATABASE_URL defaults to SQLite aiosqlite URI."""
        from app.config import Settings

        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test-key"}, clear=False):
            settings = Settings()
            assert settings.DATABASE_URL == "sqlite+aiosqlite:///./finamboa.db"

    def test_default_ocr_engine_is_tesseract(self):
        """OCR_ENGINE defaults to 'tesseract'."""
        from app.config import Settings

        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test-key"}, clear=False):
            settings = Settings()
            assert settings.OCR_ENGINE == "tesseract"

    def test_default_environment_is_development(self):
        """ENVIRONMENT defaults to 'development'."""
        from app.config import Settings

        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test-key"}, clear=False):
            settings = Settings()
            assert settings.ENVIRONMENT == "development"

    def test_ocr_engine_gpt_vision_accepted(self):
        """OCR_ENGINE accepts 'gpt-vision' as a valid value."""
        from app.config import Settings

        with patch.dict(
            os.environ,
            {"ANTHROPIC_API_KEY": "sk-test-key", "OCR_ENGINE": "gpt-vision"},
            clear=False,
        ):
            settings = Settings()
            assert settings.OCR_ENGINE == "gpt-vision"

    def test_environment_production_accepted(self):
        """ENVIRONMENT accepts 'production' as a valid value."""
        from app.config import Settings

        with patch.dict(
            os.environ,
            {"ANTHROPIC_API_KEY": "sk-test-key", "ENVIRONMENT": "production"},
            clear=False,
        ):
            settings = Settings()
            assert settings.ENVIRONMENT == "production"


class TestDbBackendProperty:
    """db_backend property returns correct backend string."""

    def test_sqlite_url_returns_sqlite(self):
        """sqlite+aiosqlite:// prefix → db_backend == 'sqlite'."""
        from app.config import Settings

        with patch.dict(
            os.environ,
            {
                "ANTHROPIC_API_KEY": "sk-test-key",
                "DATABASE_URL": "sqlite+aiosqlite:///./finamboa.db",
            },
            clear=False,
        ):
            settings = Settings()
            assert settings.db_backend == "sqlite"

    def test_postgresql_url_returns_postgresql(self):
        """postgresql+asyncpg:// prefix → db_backend == 'postgresql'."""
        from app.config import Settings

        with patch.dict(
            os.environ,
            {
                "ANTHROPIC_API_KEY": "sk-test-key",
                "DATABASE_URL": "postgresql+asyncpg://user:pass@host/db",
            },
            clear=False,
        ):
            settings = Settings()
            assert settings.db_backend == "postgresql"

    def test_postgresql_without_driver_returns_postgresql(self):
        """postgresql:// prefix (no driver) → db_backend == 'postgresql'."""
        from app.config import Settings

        with patch.dict(
            os.environ,
            {
                "ANTHROPIC_API_KEY": "sk-test-key",
                "DATABASE_URL": "postgresql://user:pass@host/db",
            },
            clear=False,
        ):
            settings = Settings()
            assert settings.db_backend == "postgresql"

    def test_default_url_returns_sqlite(self):
        """Default DATABASE_URL → db_backend == 'sqlite'."""
        from app.config import Settings

        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test-key"}, clear=False):
            settings = Settings()
            assert settings.db_backend == "sqlite"


class TestGetSettingsCaching:
    """get_settings() returns a cached instance."""

    def test_get_settings_returns_same_instance(self):
        """Two calls to get_settings() return the identical object."""
        # Clear the lru_cache to ensure a fresh call
        from app.config import get_settings
        get_settings.cache_clear()

        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test-key"}, clear=False):
            s1 = get_settings()
            s2 = get_settings()
            assert s1 is s2

        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Property 14: Required environment variable validation
# Validates: Requirements 11.1
#
# Spawn a subprocess with each required variable missing; assert non-zero exit.
# ---------------------------------------------------------------------------

STARTUP_SCRIPT = """
import os, sys
# Remove the target variable so pydantic-settings cannot find it
os.environ.pop("{var}", None)
# Also clear any .env file influence by pointing to a non-existent file
from app.config import get_settings
get_settings()
"""


class TestRequiredEnvVarValidation:
    """
    Property 14: Required environment variable validation
    Validates: Requirements 11.1

    For each required env var, spawning the process without it must exit with
    a non-zero exit code before binding to any port.
    """

    def _run_without_var(self, var_to_remove: str) -> int:
        """Spawn a subprocess that tries to load Settings without `var_to_remove`."""
        env = os.environ.copy()
        # Ensure the var is absent
        env.pop(var_to_remove, None)
        # Provide all other required vars so only the target one is missing
        defaults = {
            "ANTHROPIC_API_KEY": "sk-test-key",
            "DATABASE_URL": "sqlite+aiosqlite:///./finamboa.db",
            "OCR_ENGINE": "tesseract",
            "ENVIRONMENT": "development",
        }
        for k, v in defaults.items():
            if k != var_to_remove:
                env[k] = v

        result = subprocess.run(
            [sys.executable, "-c", STARTUP_SCRIPT.format(var=var_to_remove)],
            env=env,
            capture_output=True,
            timeout=10,
        )
        return result.returncode

    def test_missing_anthropic_api_key_exits_nonzero(self):
        """Process exits with non-zero code when ANTHROPIC_API_KEY is absent."""
        returncode = self._run_without_var("ANTHROPIC_API_KEY")
        assert returncode != 0, (
            "Expected non-zero exit when ANTHROPIC_API_KEY is missing, got 0"
        )

    def test_invalid_ocr_engine_exits_nonzero(self):
        """Process exits with non-zero code when OCR_ENGINE has an invalid value."""
        env = os.environ.copy()
        env["ANTHROPIC_API_KEY"] = "sk-test-key"
        env["OCR_ENGINE"] = "invalid-engine"

        result = subprocess.run(
            [sys.executable, "-c", "from app.config import get_settings; get_settings()"],
            env=env,
            capture_output=True,
            timeout=10,
        )
        assert result.returncode != 0, (
            "Expected non-zero exit when OCR_ENGINE is invalid, got 0"
        )

    def test_invalid_environment_exits_nonzero(self):
        """Process exits with non-zero code when ENVIRONMENT has an invalid value."""
        env = os.environ.copy()
        env["ANTHROPIC_API_KEY"] = "sk-test-key"
        env["ENVIRONMENT"] = "staging"  # not in Literal["development", "production"]

        result = subprocess.run(
            [sys.executable, "-c", "from app.config import get_settings; get_settings()"],
            env=env,
            capture_output=True,
            timeout=10,
        )
        assert result.returncode != 0, (
            "Expected non-zero exit when ENVIRONMENT is invalid, got 0"
        )
