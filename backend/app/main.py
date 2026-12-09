"""FastAPI application entrypoint for MedSupply."""

from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.core.database import db_manager
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Manage startup DB initialization and graceful shutdown."""
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("Starting %s (%s)", settings.app_name, settings.app_env)
    try:
        db_manager.ensure_indexes()
    except Exception as exc:
        logger.warning("Database index bootstrap skipped on startup: %s", exc)
    yield
    db_manager.close()
    logger.info("Shutdown complete.")


def create_app() -> FastAPI:
    """Construct and configure the MedSupply FastAPI application."""
    settings = get_settings()
    settings.validate_production_settings()
    app = FastAPI(
        title="MedSupply API",
        description="AI-Powered Healthcare Supply Chain Intelligence Platform (Simulated Decision Support)",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_url=None if settings.is_production else "/openapi.json",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)
    app.include_router(api_v1_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
