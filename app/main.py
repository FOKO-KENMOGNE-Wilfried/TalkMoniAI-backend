"""
FinaMboa FastAPI application entry point.

Configures CORS, global exception handling, startup logging, and router registration.
"""

import json
import logging
import traceback
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler — runs startup logic before serving requests."""
    settings = get_settings()

    # Initialise DB: run Alembic migrations and verify reachability (Requirements 10.3, 10.6)
    from app.db.database import init_db
    await init_db()

    startup_info = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "level": "INFO",
        "message": "FinaMboa backend started",
        "environment": settings.ENVIRONMENT,
        "db_backend": settings.db_backend,
        "ocr_engine": settings.OCR_ENGINE,
    }
    print(json.dumps(startup_info), flush=True)

    yield


app = FastAPI(
    title="FinaMboa Backend",
    description="Multi-agent AI backend for African financial institutions",
    version="1.0.0",
    lifespan=lifespan,
)

# ---------------------------------------------------------------------------
# CORS middleware — allow all origins for MVP demo phase (Requirement 11.5)
# ---------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Global exception handler — structured JSON log to stdout (Requirement 11.6)
# ---------------------------------------------------------------------------
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    tb = traceback.format_exc()
    error_log = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "level": "ERROR",
        "message": str(exc),
        "path": request.url.path,
        "trace": tb,
    }
    print(json.dumps(error_log), flush=True)
    # Also print raw traceback so uvicorn captures it in stderr
    print(tb, file=__import__('sys').stderr, flush=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


# ---------------------------------------------------------------------------
# Router registration
# Router files are created in later tasks; guarded with try/except so the
# app can start even when individual routers are not yet implemented.
# ---------------------------------------------------------------------------
try:
    from app.routers import health
    app.include_router(health.router)
except ImportError:
    pass  # health router not yet implemented

try:
    from app.routers import chat
    app.include_router(chat.router)
    app.include_router(chat.conversations_router)
except ImportError:
    pass  # chat router not yet implemented

try:
    from app.routers import advisor
    app.include_router(advisor.router)
except ImportError:
    pass  # advisor router not yet implemented

try:
    from app.routers import dashboard
    app.include_router(dashboard.router)
except ImportError:
    pass  # dashboard router not yet implemented

try:
    from app.routers import users
    app.include_router(users.router)
except ImportError:
    pass  # users router not yet implemented
