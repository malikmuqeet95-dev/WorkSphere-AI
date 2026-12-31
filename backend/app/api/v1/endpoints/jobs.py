"""Durable workspace-scoped ingestion status API."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from app.api.v1.http_security import Actor, Db, SecureRoute
from app.models.entities import IngestionJob
from app.repositories.workspace import page
from app.schemas.workspace import Page, Pagination
from app.services import workspace as workspace_service

router = APIRouter(
    prefix="/workspaces/{wid}/jobs", tags=["jobs"], route_class=SecureRoute
)


class JobView(BaseModel):
    id: UUID
    document_id: UUID
    status: str
    attempt_count: int
    index_generation: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    published_at: datetime | None
    error_code: str | None
    error_message: str | None


def view(job):
    # Do not reveal internal exception strings or lease credentials.
    code = job.error_code
    if code and (
        not code.isascii() or not code.replace("_", "").isalnum() or not code.isupper()
    ):
        code = "INGESTION_ERROR"
    return JobView(
        id=job.id,
        document_id=job.document_id,
        status=job.status,
        attempt_count=job.attempt_count,
        index_generation=job.index_generation,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        published_at=job.published_at,
        error_code=code,
        error_message=("Processing failed or is awaiting retry." if code else None),
    )


@router.get("", response_model=Page[JobView])
def list_jobs(wid: UUID, db: Db, actor: Actor, paging: Annotated[Pagination, Query()]):
    with db.begin():
        workspace_service.access(db, actor, wid, edit=True)
        rows, total = page(
            db,
            select(IngestionJob).where(IngestionJob.workspace_id == wid),
            (IngestionJob.created_at.desc(), IngestionJob.id),
            paging,
        )
        return Page[JobView](
            items=[view(job) for job in rows],
            total=total,
            offset=paging.offset,
            limit=paging.limit,
        )


@router.get("/{jid}", response_model=JobView)
def get_job(wid: UUID, jid: UUID, db: Db, actor: Actor):
    with db.begin():
        workspace_service.access(db, actor, wid)
        job = db.scalar(
            select(IngestionJob).where(
                IngestionJob.workspace_id == wid, IngestionJob.id == jid
            )
        )
        if job is None:
            raise workspace_service.NotFound("Job not found")
        return view(job)
