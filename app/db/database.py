"""
Database layer — async engine, session factory, and startup checks.

Responsibilities:
- Build the SQLAlchemy async engine from DATABASE_URL, selecting the correct
  async driver (aiosqlite for SQLite, asyncpg for PostgreSQL).
- Provide an async_sessionmaker for FastAPI dependency injection.
- Run Alembic migrations programmatically at startup.
- Verify DB reachability with 3 retries × 1s sleep before the HTTP server
  starts accepting requests.

Requirements: 10.2, 10.3, 10.6
"""

from __future__ import annotations

import asyncio
import sys
from typing import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings


# ---------------------------------------------------------------------------
# Engine and session factory
# ---------------------------------------------------------------------------

def _build_async_url(database_url: str) -> str:
    """
    Convert a plain DATABASE_URL to the correct async driver URL.

    - sqlite://  → sqlite+aiosqlite://
    - postgresql:// or postgres:// → postgresql+asyncpg://
    - Already has an async driver prefix → returned unchanged.
    """
    if database_url.startswith("sqlite+aiosqlite") or database_url.startswith(
        "postgresql+asyncpg"
    ):
        return database_url

    if database_url.startswith("sqlite"):
        # Replace 'sqlite://' with 'sqlite+aiosqlite://'
        return database_url.replace("sqlite://", "sqlite+aiosqlite://", 1)

    if database_url.startswith("postgresql://") or database_url.startswith(
        "postgres://"
    ):
        # Normalise 'postgres://' → 'postgresql+asyncpg://'
        url = database_url.replace("postgres://", "postgresql://", 1)
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)

    # Unknown scheme — return as-is and let SQLAlchemy raise a clear error
    return database_url


def _create_engine():
    """Create the async engine from the current settings."""
    settings = get_settings()
    async_url = _build_async_url(settings.DATABASE_URL)

    # SQLite requires connect_args for async usage; PostgreSQL does not.
    connect_args: dict = {}
    if async_url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}

    return create_async_engine(
        async_url,
        echo=False,
        future=True,
        connect_args=connect_args,
    )


# Module-level engine and session factory — created once at import time.
engine = _create_engine()

AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


# ---------------------------------------------------------------------------
# FastAPI dependency — get_db()
# ---------------------------------------------------------------------------

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that yields an AsyncSession.

    Commits on success; rolls back the entire transaction on any exception
    (Requirement 10.5).  The session is always closed in the finally block.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ---------------------------------------------------------------------------
# Alembic migration runner
# ---------------------------------------------------------------------------

def run_migrations() -> None:
    """
    Run all pending Alembic migrations synchronously (called from the async
    startup path via asyncio.get_event_loop().run_in_executor or directly).

    Uses alembic.config.Config and alembic.command.upgrade so that migrations
    are applied programmatically without spawning a subprocess.

    Requirement 10.3 — migrations must complete before the HTTP server starts.
    """
    import os

    from alembic import command
    from alembic.config import Config

    # Locate alembic.ini relative to the project root (two levels up from this
    # file: app/db/database.py → app/ → project root).
    project_root = os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )
    alembic_cfg_path = os.path.join(project_root, "alembic.ini")

    cfg = Config(alembic_cfg_path)
    # Override the sqlalchemy.url in alembic.ini with the runtime DATABASE_URL
    # so that the same config works for both SQLite and PostgreSQL.
    settings = get_settings()
    cfg.set_main_option("sqlalchemy.url", _build_async_url(settings.DATABASE_URL))

    command.upgrade(cfg, "head")


# ---------------------------------------------------------------------------
# DB reachability check
# ---------------------------------------------------------------------------

async def check_db_health() -> bool:
    """
    Quick single-attempt DB ping for the /health endpoint.
    Returns True if reachable, False otherwise (Requirement 11.3).
    """
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001
        return False


async def check_db_reachability(retries: int = 3, delay: float = 1.0) -> None:
    """
    Attempt a simple ``SELECT 1`` query up to *retries* times with *delay*
    seconds between attempts.

    Raises RuntimeError if all attempts fail (Requirement 10.6).
    """
    last_exc: Exception | None = None

    for attempt in range(1, retries + 1):
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return  # success
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt < retries:
                await asyncio.sleep(delay)

    raise RuntimeError(
        f"Database unreachable after {retries} attempts. "
        f"Last error: {last_exc}"
    )


# ---------------------------------------------------------------------------
# Startup orchestrator
# ---------------------------------------------------------------------------

async def init_db() -> None:
    """
    Startup function called from the FastAPI lifespan handler.

    1. Runs Alembic migrations (synchronous, offloaded to a thread executor).
    2. Verifies DB reachability with 3 retries × 1s.

    Exits with code 1 on any failure so Railway / Docker restarts the container
    rather than serving requests against a broken DB (Requirements 10.3, 10.6).
    """
    import logging

    logger = logging.getLogger(__name__)

    # Step 1 — run migrations in a thread pool to avoid blocking the event loop
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, run_migrations)
        logger.info("Alembic migrations applied successfully.")
    except Exception as exc:  # noqa: BLE001
        logger.critical("Alembic migration failed: %s", exc, exc_info=True)
        sys.exit(1)

    # Step 2 — verify DB is reachable
    try:
        await check_db_reachability()
        logger.info("Database reachability check passed.")
    except RuntimeError as exc:
        logger.critical("Database reachability check failed: %s", exc)
        sys.exit(1)
