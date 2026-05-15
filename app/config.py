"""
Application configuration using pydantic-settings.

Reads all required environment variables at startup. Exits with code 1 if any
required variable is missing (Requirement 11.1).
"""

import sys
from functools import lru_cache
from typing import Literal

try:
    from pydantic_settings import BaseSettings
except ImportError:  # pragma: no cover
    from pydantic import BaseSettings  # type: ignore[no-redef]

from pydantic import field_validator


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    ANTHROPIC_API_KEY: str
    DATABASE_URL: str = "sqlite+aiosqlite:///./finamboa.db"
    OCR_ENGINE: Literal["tesseract", "gpt-vision"] = "tesseract"
    ENVIRONMENT: Literal["development", "production"] = "development"

    @property
    def db_backend(self) -> str:
        """Return 'sqlite' or 'postgresql' based on DATABASE_URL."""
        if self.DATABASE_URL.startswith("postgresql"):
            return "postgresql"
        return "sqlite"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance. Exits with code 1 on validation error."""
    try:
        return Settings()  # type: ignore[call-arg]
    except Exception as exc:  # pydantic ValidationError
        print(f"[FATAL] Configuration error: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
