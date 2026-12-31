"""Database queries only. Services own transactions and access decisions."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import Document, IngestionJob, User, Workspace, WorkspaceMember
from app.schemas.workspace import Pagination


def active_user(db: Session, uid: UUID):
    return db.scalar(select(User).where(User.id == uid, User.is_active.is_(True)))


def workspace(db: Session, wid: UUID, *, lock: bool = False):
    stmt = select(Workspace).where(Workspace.id == wid)
    return db.scalar(stmt.with_for_update() if lock else stmt)


def membership(db: Session, wid: UUID, uid: UUID):
    return db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == wid, WorkspaceMember.user_id == uid
        )
    )


def active_admin_count(db: Session, wid: UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(WorkspaceMember)
            .join(User, User.id == WorkspaceMember.user_id)
            .where(
                WorkspaceMember.workspace_id == wid,
                WorkspaceMember.role == "ADMIN",
                User.is_active.is_(True),
            )
        )
        or 0
    )


def page(db: Session, stmt, order_by, paging: Pagination):
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(*order_by).offset(paging.offset).limit(paging.limit)
    ).all()
    return rows, total


def workspaces_for(db: Session, uid: UUID, paging: Pagination):
    stmt = (
        select(Workspace)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == uid)
    )
    return page(db, stmt, (Workspace.created_at.desc(), Workspace.id), paging)


def members_for(db: Session, wid: UUID, paging: Pagination):
    stmt = select(WorkspaceMember).where(WorkspaceMember.workspace_id == wid)
    return page(db, stmt, (WorkspaceMember.created_at, WorkspaceMember.id), paging)


def document(db: Session, wid: UUID, did: UUID):
    return db.scalar(
        select(Document).where(Document.workspace_id == wid, Document.id == did)
    )


def documents_for(db: Session, wid: UUID, paging: Pagination):
    stmt = select(Document).where(
        Document.workspace_id == wid, Document.is_current.is_(True)
    )
    return page(db, stmt, (Document.created_at.desc(), Document.id), paging)


def active_job(db: Session, wid: UUID, did: UUID):
    return db.scalar(
        select(IngestionJob).where(
            IngestionJob.workspace_id == wid,
            IngestionJob.document_id == did,
            IngestionJob.status.in_(("QUEUED", "RUNNING")),
        )
    )
