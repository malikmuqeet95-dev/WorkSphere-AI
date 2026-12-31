"""Explicit opt-in tests: real PostgreSQL, a random disposable database."""

import os
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.migration_support import (
    project_engine,
    run_revision,
    temporary_database,
    verify_schema,
)
from app.models.entities import (
    AuditLog,
    Document,
    DocumentChunk,
    IngestionJob,
    User,
    Workspace,
    WorkspaceMember,
)
from app.schemas.workspace import (
    DocumentRegistration,
    MemberAdd,
    Pagination,
    WorkspaceCreate,
    WorkspaceUpdate,
)
from app.services import workspace as svc

pytestmark = pytest.mark.skipif(
    os.getenv("WORKSPHERE_RUN_DB_TESTS") != "1",
    reason="Explicit local PostgreSQL test opt-in required",
)


@pytest.fixture(scope="module")
def test_engine():
    with temporary_database(project_engine()) as engine:
        run_revision(engine, "upgrade", "head")
        yield engine


@pytest.fixture
def db(test_engine):
    # Real service commits release SAVEPOINTs, not the outer test transaction.
    with test_engine.connect() as conn:
        outer = conn.begin()
        try:
            with Session(
                bind=conn, join_transaction_mode="create_savepoint"
            ) as session:
                yield session
        finally:
            outer.rollback()


@pytest.fixture
def users(db):
    with db.begin():
        result = []
        for i in range(4):
            row = User(
                email=f"test-{uuid4().hex}@example.test",
                full_name=f"Test {i}",
                password_hash="fixture-not-a-real-password",
                is_active=i != 3,
            )
            db.add(row)
            db.flush()
            result.append((row.id, row.email))
    return result


@pytest.fixture
def workspace_pair(db, users):
    a = svc.create_workspace(db, users[0][0], WorkspaceCreate(name="Alpha"))
    b = svc.create_workspace(db, users[2][0], WorkspaceCreate(name="Beta"))
    return a, b


def receipt(digest="a" * 64):
    return DocumentRegistration(
        document_id=uuid4(),
        filename="test.pdf",
        mime_type="application/pdf",
        size_bytes=32,
        sha256=digest,
    )


def test_live_schema_matches_models(test_engine):
    verify_schema(test_engine)


def test_create_workspace_atomic_admin_and_audit(db, users):
    uid = users[0][0]
    ws = svc.create_workspace(db, uid, WorkspaceCreate(name="Team"))
    with db.begin():
        member = db.scalar(
            select(WorkspaceMember).where(WorkspaceMember.workspace_id == ws.id)
        )
        assert member.user_id == uid and member.role == "ADMIN"
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(
                    AuditLog.workspace_id == ws.id,
                    AuditLog.action == "WORKSPACE_CREATED",
                )
            )
            == 1
        )


def test_create_workspace_rollback_if_audit_fails(db, users, monkeypatch):
    def fail(*args):
        raise RuntimeError("simulated audit failure")

    monkeypatch.setattr(svc, "audit", fail)
    with pytest.raises(RuntimeError, match="simulated audit failure"):
        svc.create_workspace(db, users[0][0], WorkspaceCreate(name="rollback"))
    with db.begin():
        assert db.scalar(select(func.count()).select_from(Workspace)) == 0
        assert db.scalar(select(func.count()).select_from(WorkspaceMember)) == 0


def test_inactive_actor_denied(db, users):
    with pytest.raises(svc.Unauthorized):
        svc.create_workspace(db, users[3][0], WorkspaceCreate(name="Denied"))


def test_workspace_list_scope_and_pagination(db, users, workspace_pair):
    a, _ = workspace_pair
    svc.create_workspace(db, users[0][0], WorkspaceCreate(name="Second"))
    result = svc.list_workspaces(db, users[0][0], Pagination(limit=1, offset=0))
    assert result.total == 2 and len(result.items) == 1
    second = svc.list_workspaces(db, users[0][0], Pagination(limit=1, offset=1))
    assert result.items[0].id != second.items[0].id
    assert a.id in {result.items[0].id, second.items[0].id}


def test_cross_workspace_denied(db, users, workspace_pair):
    _, b = workspace_pair
    with pytest.raises(svc.NotFound):
        svc.get_workspace(db, users[0][0], b.id)


def test_workspace_patch(db, users, workspace_pair):
    a, _ = workspace_pair
    result = svc.update_workspace(
        db, users[0][0], a.id, WorkspaceUpdate(name="Updated")
    )
    assert result.name == "Updated"


def test_member_permissions(db, users, workspace_pair):
    a, _ = workspace_pair
    admin, member = users[0][0], users[1][0]
    svc.add_member(db, admin, a.id, MemberAdd(email=users[1][1]))
    assert svc.get_workspace(db, member, a.id).id == a.id
    with pytest.raises(svc.Forbidden):
        svc.update_workspace(db, member, a.id, WorkspaceUpdate(name="Denied"))
    with pytest.raises(svc.Forbidden):
        svc.list_members(db, member, a.id, Pagination())
    assert svc.list_members(db, admin, a.id, Pagination()).total == 2


def test_duplicate_member_and_rollback(db, users, workspace_pair):
    a, _ = workspace_pair
    member = MemberAdd(email=users[1][1])
    svc.add_member(db, users[0][0], a.id, member)
    with pytest.raises(svc.Conflict):
        svc.add_member(db, users[0][0], a.id, member)
    assert svc.list_members(db, users[0][0], a.id, Pagination()).total == 2


def test_last_admin_protected(db, users, workspace_pair):
    a, _ = workspace_pair
    uid = users[0][0]
    with pytest.raises(svc.Conflict):
        svc.remove_member(db, uid, a.id, uid)
    other = svc.add_member(db, uid, a.id, MemberAdd(email=users[1][1], role="ADMIN"))
    svc.remove_member(db, uid, a.id, uid)
    assert svc.get_workspace(db, other.user_id, a.id).id == a.id
    with pytest.raises(svc.NotFound):
        svc.get_workspace(db, uid, a.id)


def test_register_document_and_job_atomic(db, users, workspace_pair):
    a, _ = workspace_pair
    data = receipt()
    queued = svc.register_uploaded_document(db, users[0][0], a.id, data)
    assert queued.status == "PENDING"
    with db.begin():
        doc = db.get(Document, queued.document_id)
        job = db.get(IngestionJob, queued.job_id)
        assert (
            doc.storage_key
            == f"workspaces/{a.id}/documents/{data.document_id}/original"
        )
        assert job.document_id == doc.id and job.status == "QUEUED"
        assert job.index_generation == doc.index_generation == 1
        assert job.published_at is None
    assert (
        "storage_key"
        not in svc.get_document(db, users[0][0], a.id, queued.document_id).model_dump()
    )


def test_document_registration_rollback(db, users, workspace_pair, monkeypatch):
    a, _ = workspace_pair

    def fail(*args):
        raise RuntimeError("simulated audit failure")

    monkeypatch.setattr(svc, "audit", fail)
    with pytest.raises(RuntimeError, match="simulated audit failure"):
        svc.register_uploaded_document(db, users[0][0], a.id, receipt())
    with db.begin():
        assert db.scalar(select(func.count()).select_from(Document)) == 0
        assert db.scalar(select(func.count()).select_from(IngestionJob)) == 0


def test_duplicate_document_within_workspace_only(db, users, workspace_pair):
    a, b = workspace_pair
    svc.register_uploaded_document(db, users[0][0], a.id, receipt())
    with pytest.raises(svc.Conflict):
        svc.register_uploaded_document(db, users[0][0], a.id, receipt())
    svc.register_uploaded_document(db, users[2][0], b.id, receipt())
    assert svc.list_documents(db, users[0][0], a.id, Pagination()).total == 1


def test_document_scope_and_member_permissions(db, users, workspace_pair):
    a, b = workspace_pair
    uid, member = users[0][0], users[1][0]
    doc = svc.register_uploaded_document(db, uid, a.id, receipt())
    svc.add_member(db, uid, a.id, MemberAdd(email=users[1][1]))
    assert svc.get_document(db, member, a.id, doc.document_id).id == doc.document_id
    with pytest.raises(svc.Forbidden):
        svc.register_uploaded_document(db, member, a.id, receipt())
    with pytest.raises(svc.Forbidden):
        svc.request_document_deletion(db, member, a.id, doc.document_id)
    with pytest.raises(svc.NotFound):
        svc.get_document(db, users[2][0], b.id, doc.document_id)


def test_delete_is_idempotent_and_preserves_record(db, users, workspace_pair):
    a, _ = workspace_pair
    uid = users[0][0]
    doc = svc.register_uploaded_document(db, uid, a.id, receipt())
    for _ in range(2):
        assert (
            svc.request_document_deletion(db, uid, a.id, doc.document_id).status
            == "DELETING"
        )
    current = svc.get_document(db, uid, a.id, doc.document_id)
    assert current.index_generation == 2
    with db.begin():
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.action == "DOCUMENT_DELETION_REQUESTED")
            )
            == 1
        )


def test_retry_failed_document(db, users, workspace_pair):
    a, _ = workspace_pair
    uid = users[0][0]
    doc = svc.register_uploaded_document(db, uid, a.id, receipt())
    with pytest.raises(svc.Conflict):
        svc.retry_document(db, uid, a.id, doc.document_id)
    with db.begin():
        db.get(Document, doc.document_id).status = "FAILED"
        job = db.get(IngestionJob, doc.job_id)
        job.status = "FAILED"
        job.finished_at = func.now()
    retried = svc.retry_document(db, uid, a.id, doc.document_id)
    assert retried.job_id != doc.job_id
    with db.begin():
        assert db.get(IngestionJob, retried.job_id).index_generation == 2
    with pytest.raises(svc.Conflict):
        svc.retry_document(db, uid, a.id, doc.document_id)


def test_real_composite_fk_rejects_cross_workspace_chunk(db, users, workspace_pair):
    a, b = workspace_pair
    doc = svc.register_uploaded_document(db, users[0][0], a.id, receipt())
    with pytest.raises(IntegrityError), db.begin():
        db.add(
            DocumentChunk(
                workspace_id=b.id,
                document_id=doc.document_id,
                chunk_index=0,
                content="test",
                token_count=1,
                source_locator={},
                metadata_={},
                index_generation=1,
                embedding_version="test",
            )
        )
        db.flush()


def test_real_partial_unique_index_rejects_second_active_job(db, users, workspace_pair):
    a, _ = workspace_pair
    doc = svc.register_uploaded_document(db, users[0][0], a.id, receipt())
    with pytest.raises(IntegrityError), db.begin():
        db.add(
            IngestionJob(
                workspace_id=a.id,
                document_id=doc.document_id,
                status="QUEUED",
                index_generation=1,
            )
        )
        db.flush()


def test_real_check_constraint_rejects_invalid_state(db, users, workspace_pair):
    a, _ = workspace_pair
    doc = svc.register_uploaded_document(db, users[0][0], a.id, receipt())
    with pytest.raises(IntegrityError), db.begin():
        db.get(Document, doc.document_id).status = "WRONG"
        db.flush()
