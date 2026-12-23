import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.v1.endpoints.system import health
from app.api.v1.http_security import configure_phase5_cors
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import dispose_engine

settings = get_settings()

configure_logging()

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logger.info("WorkSphere AI application starting")

    try:
        yield
    finally:
        dispose_engine()
        logger.info("WorkSphere AI application stopping")


def create_app() -> FastAPI:
    application = FastAPI(
        title=settings.app_name,
        description=("Enterprise AI Knowledge and Workflow Automation Platform"),
        version=settings.app_version,
        lifespan=lifespan,
    )

    application.include_router(
        api_router,
        prefix=settings.api_v1_prefix,
    )

    @application.get("/")
    def root() -> dict[str, str]:
        return {
            "application": settings.app_name,
            "version": settings.app_version,
            "status": "running",
        }

    # Preserve compatibility with the Phase 3 frontend.
    application.add_api_route(
        "/health",
        health,
        methods=["GET"],
        include_in_schema=False,
    )

    return application


app = create_app()

# Phase 5: configure one exact-origin credentialed CORS policy.
configure_phase5_cors(app)
