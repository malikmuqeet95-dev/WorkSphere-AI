"""Document metadata and durable retry/deletion intent routes."""

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.v1.http_security import Actor, Db, SecureRoute
from app.ingestion.dispatch import publish_delete, publish_job
from app.schemas.workspace import (
    DocumentDeletion,
    DocumentQueued,
    DocumentView,
    Page,
    Pagination,
)
from app.services import workspace as workspace_service

router = APIRouter(
    prefix="/workspaces/{wid}/documents", tags=["documents"], route_class=SecureRoute
)
Paging = Annotated[Pagination, Query()]
logger = logging.getLogger(__name__)


@router.get("", response_model=Page[DocumentView])
def list_documents(wid: UUID, db: Db, actor: Actor, paging: Paging):
    return workspace_service.list_documents(db, actor, wid, paging)


@router.get("/{did}", response_model=DocumentView)
def get_document(wid: UUID, did: UUID, db: Db, actor: Actor):
    return workspace_service.get_document(db, actor, wid, did)


@router.delete("/{did}", status_code=202, response_model=DocumentDeletion)
def delete_document(wid: UUID, did: UUID, db: Db, actor: Actor):
    result = workspace_service.request_document_deletion(db, actor, wid, did)
    try:
        publish_delete(wid, did)
    except Exception:
        logger.warning("Deletion publication deferred")
    return result


@router.post("/{did}/retry", status_code=202, response_model=DocumentQueued)
def retry_document(wid: UUID, did: UUID, db: Db, actor: Actor):
    result = workspace_service.retry_document(db, actor, wid, did)
    try:
        publish_job(result.job_id)
    except Exception:
        logger.warning("Retry publication deferred")
    return result


@router.post("/{did}/reindex", status_code=202, response_model=DocumentQueued)
def reindex(wid: UUID, did: UUID, db: Db, actor: Actor):
    result = workspace_service.reindex(db, actor, wid, did)
    try:
        publish_job(result.job_id)
    except Exception:
        logger.warning("Reindex publication deferred")
    return result
