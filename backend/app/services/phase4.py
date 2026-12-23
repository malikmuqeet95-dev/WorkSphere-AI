"""Transactional workspace/document metadata services.

actor_id must come from trusted authentication (Phase 5), never a client
payload. Functions accept a fresh Session and own exactly one transaction.
External file/queue operations are deliberately not implemented here.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.entities import (
    AuditLog,
    Document,
    IngestionJob,
    User,
    Workspace,
    WorkspaceMember,
)
from app.repositories import phase4 as repo
from app.schemas.phase4 import (
    DocumentDeletion,
    DocumentQueued,
    DocumentRegistration,
    DocumentView,
    MemberAdd,
    MemberView,
    Page,
    Pagination,
    WorkspaceCreate,
    WorkspaceUpdate,
    WorkspaceView,
)


class ServiceError(Exception):
    pass


class Unauthorized(ServiceError):
    pass


class NotFound(ServiceError):
    pass


class Forbidden(ServiceError):
    pass


class Conflict(ServiceError):
    pass


def actor(db: Session, actor_id: UUID):
    user = repo.active_user(db, actor_id)
    if user is None:
        raise Unauthorized("Inactive or unknown actor")
    return user


def access(db: Session, actor_id: UUID, wid: UUID, *, admin=False, lock=False):
    actor(db, actor_id)
    # Every service mutation locks the workspace before the membership check.
    # This serializes membership edits and document metadata changes.
    ws = repo.workspace(db, wid, lock=lock)
    member = repo.membership(db, wid, actor_id) if ws is not None else None
    if member is None:
        raise NotFound("Workspace not found")
    if admin and member.role != "ADMIN":
        raise Forbidden("Administrator permission required")
    return ws


def audit(db, actor_id, wid, action, resource_type, resource_id):
    db.add(
        AuditLog(
            workspace_id=wid,
            actor_user_id=actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            metadata_={},
        )
    )


def result_page(rows, total, paging, model):
    return Page[model](
        items=[model.model_validate(row) for row in rows],
        total=total,
        limit=paging.limit,
        offset=paging.offset,
    )


def create_workspace(db: Session, actor_id: UUID, data: WorkspaceCreate):
    with db.begin():
        actor(db, actor_id)
        ws = Workspace(
            name=data.name, description=data.description, created_by=actor_id
        )
        db.add(ws)
        db.flush()
        db.add(WorkspaceMember(workspace_id=ws.id, user_id=actor_id, role="ADMIN"))
        audit(db, actor_id, ws.id, "WORKSPACE_CREATED", "workspace", ws.id)
        db.flush()
        result = WorkspaceView.model_validate(ws)
    return result


def list_workspaces(db: Session, actor_id: UUID, paging: Pagination):
    with db.begin():
        actor(db, actor_id)
        rows, total = repo.workspaces_for(db, actor_id, paging)
        return result_page(rows, total, paging, WorkspaceView)


def get_workspace(db: Session, actor_id: UUID, wid: UUID):
    with db.begin():
        return WorkspaceView.model_validate(access(db, actor_id, wid))


def update_workspace(db: Session, actor_id: UUID, wid: UUID, data: WorkspaceUpdate):
    with db.begin():
        ws = access(db, actor_id, wid, admin=True, lock=True)
        for key, value in data.model_dump(exclude_unset=True).items():
            setattr(ws, key, value)
        audit(db, actor_id, wid, "WORKSPACE_UPDATED", "workspace", wid)
        db.flush()
        db.refresh(ws)
        return WorkspaceView.model_validate(ws)


def list_members(db: Session, actor_id: UUID, wid: UUID, paging: Pagination):
    with db.begin():
        access(db, actor_id, wid, admin=True)
        rows, total = repo.members_for(db, wid, paging)
        return result_page(rows, total, paging, MemberView)


def add_member(db: Session, actor_id: UUID, wid: UUID, data: MemberAdd):
    try:
        with db.begin():
            access(db, actor_id, wid, admin=True, lock=True)
            user = db.scalar(
                select(User).where(User.email == data.email, User.is_active.is_(True))
            )
            if user is None:
                raise NotFound("Active user not found")
            member = WorkspaceMember(workspace_id=wid, user_id=user.id, role=data.role)
            db.add(member)
            db.flush()
            audit(db, actor_id, wid, "MEMBER_ADDED", "workspace_member", member.id)
            return MemberView.model_validate(member)
    except IntegrityError as exc:
        if constraint_name(exc) == "uq_workspace_members_workspace_user":
            raise Conflict("User is already a workspace member") from exc
        raise


def remove_member(db: Session, actor_id: UUID, wid: UUID, uid: UUID):
    with db.begin():
        access(db, actor_id, wid, admin=True, lock=True)
        member = repo.membership(db, wid, uid)
        if member is None:
            raise NotFound("Member not found")
        if member.role == "ADMIN" and repo.active_user(db, uid) is not None:
            if repo.active_admin_count(db, wid) <= 1:
                raise Conflict("Cannot remove the last active administrator")
        audit(db, actor_id, wid, "MEMBER_REMOVED", "workspace_member", member.id)
        db.delete(member)
        db.flush()


def constraint_name(exc: IntegrityError):
    return getattr(getattr(exc.orig, "diag", None), "constraint_name", None)


def require_document(db, wid, did):
    doc = repo.document(db, wid, did)
    if doc is None:
        raise NotFound("Document not found")
    return doc


def queue(db, doc):
    job = IngestionJob(
        workspace_id=doc.workspace_id,
        document_id=doc.id,
        status="QUEUED",
        index_generation=doc.index_generation,
    )
    db.add(job)
    db.flush()
    return DocumentQueued(
        document_id=doc.id, job_id=job.id, filename=doc.filename, status=doc.status
    )


def register_uploaded_document(
    db: Session, actor_id: UUID, wid: UUID, receipt: DocumentRegistration
):
    """Called only after future upload code verified bytes in private storage."""
    try:
        with db.begin():
            access(db, actor_id, wid, admin=True, lock=True)
            doc = Document(
                id=receipt.document_id,
                workspace_id=wid,
                uploaded_by=actor_id,
                filename=receipt.filename,
                mime_type=receipt.mime_type,
                size_bytes=receipt.size_bytes,
                sha256=receipt.sha256,
                storage_key=f"workspaces/{wid}/documents/{receipt.document_id}/original",
                status="PENDING",
                index_generation=1,
            )
            db.add(doc)
            db.flush()
            result = queue(db, doc)
            audit(db, actor_id, wid, "DOCUMENT_REGISTERED", "document", doc.id)
            return result
    except IntegrityError as exc:
        if constraint_name(exc) in {
            "uq_documents_workspace_sha256",
            "pk_documents",
            "uq_documents_storage_key",
        }:
            raise Conflict("Document already registered") from exc
        raise


def list_documents(db: Session, actor_id: UUID, wid: UUID, paging: Pagination):
    with db.begin():
        access(db, actor_id, wid)
        rows, total = repo.documents_for(db, wid, paging)
        return result_page(rows, total, paging, DocumentView)


def get_document(db: Session, actor_id: UUID, wid: UUID, did: UUID):
    with db.begin():
        access(db, actor_id, wid)
        return DocumentView.model_validate(require_document(db, wid, did))


def request_document_deletion(db: Session, actor_id: UUID, wid: UUID, did: UUID):
    """Persist a deletion intent. Phase 7 reconciles storage/vector cleanup."""
    with db.begin():
        access(db, actor_id, wid, admin=True, lock=True)
        doc = require_document(db, wid, did)
        if doc.status != "DELETING":
            doc.status = "DELETING"
            doc.index_generation += 1
            audit(db, actor_id, wid, "DOCUMENT_DELETION_REQUESTED", "document", did)
        db.flush()
        return DocumentDeletion(document_id=doc.id)


def retry_document(db: Session, actor_id: UUID, wid: UUID, did: UUID):
    with db.begin():
        access(db, actor_id, wid, admin=True, lock=True)
        doc = require_document(db, wid, did)
        if doc.status != "FAILED" or repo.active_job(db, wid, did) is not None:
            raise Conflict("Only failed documents without an active job can retry")
        doc.status = "PENDING"
        doc.index_generation += 1
        db.flush()
        result = queue(db, doc)
        audit(db, actor_id, wid, "DOCUMENT_RETRY_REQUESTED", "document", did)
        return result
