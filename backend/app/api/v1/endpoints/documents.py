"""Document metadata and intent routes; no raw uploads/downloads until Phase 7."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.v1.http_security import Actor, Db, SecureRoute
from app.schemas.phase4 import (
    DocumentDeletion,
    DocumentQueued,
    DocumentView,
    Page,
    Pagination,
)
from app.services import phase4

router = APIRouter(
    prefix="/workspaces/{wid}/documents", tags=["documents"], route_class=SecureRoute
)
Paging = Annotated[Pagination, Query()]


@router.get("", response_model=Page[DocumentView])
def list_documents(wid: UUID, db: Db, actor: Actor, paging: Paging):
    return phase4.list_documents(db, actor, wid, paging)


@router.get("/{did}", response_model=DocumentView)
def get_document(wid: UUID, did: UUID, db: Db, actor: Actor):
    return phase4.get_document(db, actor, wid, did)


@router.delete("/{did}", status_code=202, response_model=DocumentDeletion)
def delete_document(wid: UUID, did: UUID, db: Db, actor: Actor):
    return phase4.request_document_deletion(db, actor, wid, did)


@router.post("/{did}/retry", status_code=202, response_model=DocumentQueued)
def retry_document(wid: UUID, did: UUID, db: Db, actor: Actor):
    return phase4.retry_document(db, actor, wid, did)
