"""System health endpoint."""

import logging
from fastapi import APIRouter
from app.core.config import get_settings
from app.core.database import db_manager
from app.models.common import HealthResponse

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    """Return service health ('ok' or 'degraded'), MongoDB status, and Gemini config status."""
    settings = get_settings()
    db_ok = db_manager.ping()
    if not db_ok:
        logger.warning("Health check reporting degraded status: MongoDB unavailable.")

    return HealthResponse(
        status="ok" if db_ok else "degraded",
        app_name=settings.app_name,
        database_connected=db_ok,
        gemini_configured=bool(settings.gemini_api_key and "your_gemini" not in settings.gemini_api_key),
    )
