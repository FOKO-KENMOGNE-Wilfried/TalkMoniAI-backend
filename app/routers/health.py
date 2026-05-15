"""
Health check router — Requirement 11.2 / 11.3
"""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.db.database import check_db_health

router = APIRouter(prefix="/api", tags=["Health"])


@router.get("/health")
async def health_check():
    """
    Returns 200 {"status": "ok"} when the service and DB are healthy.
    Returns 503 {"status": "degraded", "reason": "db_unavailable"} when DB is unreachable.
    """
    db_ok = await check_db_health()
    if db_ok:
        return {"status": "ok"}
    return JSONResponse(
        status_code=503,
        content={"status": "degraded", "reason": "db_unavailable"},
    )
