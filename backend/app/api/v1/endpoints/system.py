from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.db.migration_support import REVISION
from app.db.session import get_engine

router = APIRouter(tags=["System"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/version")
def version() -> dict[str, str]:
    settings = get_settings()

    return {
        "application": settings.app_name,
        "version": settings.app_version,
    }


@router.get("/ready")
def readiness() -> JSONResponse:
    try:
        with get_engine().connect() as connection:
            revisions = connection.scalars(
                text("SELECT version_num FROM alembic_version")
            )
            if revisions.all() != [REVISION]:
                return JSONResponse(
                    status_code=503,
                    content={"status": "not_ready", "database": "migration_required"},
                )

    except (SQLAlchemyError, RuntimeError):
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "database": "unavailable",
            },
        )

    return JSONResponse(
        status_code=200,
        content={
            "status": "ready",
            "database": "available",
        },
    )
