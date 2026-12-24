"""Opt-in PostgreSQL integration with isolated DB and storage doubles."""

import hashlib
import os
from datetime import timedelta
from uuid import uuid4

import pytest
from qdrant_client import QdrantClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace

from app.db.migration_support import project_engine, run_revision, temporary_database
from app.ingestion import lifecycle
from app.ingestion.embeddings import DIMENSION, ModelUnavailable
from app.ingestion.vectors import VectorIndex
from app.models.entities import Document, DocumentChunk, IngestionJob, User
from app.schemas.phase4 import DocumentRegistration, WorkspaceCreate
from app.services import phase4

pytestmark = pytest.mark.skipif(
    os.getenv("WORKSPHERE_RUN_DB_TESTS") != "1",
    reason="Explicit local database opt-in required",
)


class MemoryStore:
    def __init__(self):
        self.objects = {}

    def get(self, key, **kwargs):
        return self.objects[key]

    def put(self, key, data, mime):
        self.objects[key] = data

    def delete_prefix(self, prefix):
        self.objects = {
            k: v for k, v in self.objects.items() if not k.startswith(prefix)
        }


class Encoder:
    def __init__(self):
        self.tokenizer = Tokenizer(
            WordLevel({"[UNK]": 0, "word": 1}, unk_token="[UNK]")
        )
        self.tokenizer.pre_tokenizer = Whitespace()

    def encode(self, texts):
        return [([1.0] * DIMENSION, [1], [1.0]) for _ in texts]


@pytest.fixture(scope="module")
def engine():
    with temporary_database(project_engine()) as db:
        run_revision(db, "upgrade", "head")
        yield db


@pytest.fixture
def context(engine, monkeypatch):
    factory = sessionmaker(engine, expire_on_commit=False)
    store = MemoryStore()
    client = QdrantClient(":memory:")
    index = VectorIndex(client, "phase7-test")
    monkeypatch.setattr(lifecycle, "get_session_factory", lambda: factory)
    monkeypatch.setattr(lifecycle, "ObjectStore", lambda: store)
    monkeypatch.setattr(lifecycle, "VectorIndex", lambda: index)
    monkeypatch.setattr(lifecycle, "get_encoder", Encoder)
    with factory() as db:
        with db.begin():
            user = User(
                email=f"{uuid4().hex}@example.test",
                full_name="Test",
                password_hash="synthetic",
                is_active=True,
            )
            db.add(user)
            db.flush()
            uid = user.id
        wid = phase4.create_workspace(db, uid, WorkspaceCreate(name="Phase 7 test")).id
    yield factory, store, index, uid, wid
    client.close()


def create(context, raw=b"word word"):
    factory, store, _, uid, wid = context
    did = uuid4()
    receipt = DocumentRegistration(
        document_id=did,
        filename="fixture.txt",
        mime_type="text/plain",
        size_bytes=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
    )
    with factory() as db:
        queued = phase4.register_uploaded_document(db, uid, wid, receipt)
    store.objects[f"workspaces/{wid}/documents/{did}/original"] = raw
    return did, queued.job_id


def states(context, did, jid):
    factory = context[0]
    with factory() as db:
        job, doc = db.get(IngestionJob, jid), db.get(Document, did)
        return doc.status, job.status, job.attempt_count


def test_complete_pipeline_and_duplicate_delivery(context):
    did, jid = create(context)
    assert lifecycle.run_job(jid) == "SUCCEEDED"
    assert states(context, did, jid) == ("READY", "SUCCEEDED", 1)
    assert lifecycle.run_job(jid) == "SKIPPED"
    factory, _, index, _, wid = context
    with factory() as db:
        rows = db.scalars(
            select(DocumentChunk).where(DocumentChunk.document_id == did)
        ).all()
        assert rows and index.count(wid, did) == len(rows)
        index.verify(wid, did, 1, [c.id for c in rows])


def test_deterministic_failure_not_retried(context):
    did, jid = create(context, b" \n")
    assert lifecycle.run_job(jid) == "FAILED"
    assert states(context, did, jid) == ("FAILED", "FAILED", 1)


def test_transient_retry_limit(context, monkeypatch):
    did, jid = create(context)

    def fail():
        raise ModelUnavailable("synthetic")

    monkeypatch.setattr(lifecycle, "get_encoder", fail)
    assert lifecycle.run_job(jid) == "QUEUED"
    assert lifecycle.run_job(jid) == "QUEUED"
    assert lifecycle.run_job(jid) == "FAILED"
    assert states(context, did, jid) == ("FAILED", "FAILED", 3)


def test_expired_lease_fences_old_worker(context):
    did, jid = create(context)
    old = lifecycle.claim_job(jid)
    assert old is not None and lifecycle.claim_job(jid) is None
    with context[0]() as db, db.begin():
        db.get(IngestionJob, jid).lease_expires_at = lifecycle.now() - timedelta(
            seconds=1
        )
    fresh = lifecycle.claim_job(jid)
    assert fresh is not None and fresh.token != old.token
    with context[0]() as db, db.begin(), pytest.raises(lifecycle.StaleClaim):
        lifecycle.require_claim(db, old)
    assert lifecycle.process(fresh) == "SUCCEEDED"
    assert states(context, did, jid) == ("READY", "SUCCEEDED", 2)


def test_deletion_fences_and_cleans(context):
    did, jid = create(context)
    assert lifecycle.run_job(jid) == "SUCCEEDED"
    factory, store, index, uid, wid = context
    with factory() as db:
        phase4.request_document_deletion(db, uid, wid, did)
    assert lifecycle.purge_document(wid, did) == "DELETED"
    assert lifecycle.purge_document(wid, did) == "SKIPPED"
    assert lifecycle.run_job(jid) == "SKIPPED"
    with factory() as db:
        assert db.get(Document, did) is None and db.get(IngestionJob, jid) is None
        assert not db.scalars(
            select(DocumentChunk).where(DocumentChunk.document_id == did)
        ).all()
    assert not store.objects
    assert index.count(wid, did) == 0


def test_admin_retry_creates_new_generation(context, monkeypatch):
    did, jid = create(context, b" \n")
    assert lifecycle.run_job(jid) == "FAILED"
    factory, _, _, uid, wid = context
    with factory() as db:
        retry = phase4.retry_document(db, uid, wid, did)
    assert retry.job_id != jid
    assert lifecycle.run_job(jid) == "SKIPPED"
    claim = lifecycle.claim_job(retry.job_id)
    assert claim.generation == 2


def test_partial_index_rollback_and_repair(context, monkeypatch):
    from app.ingestion.vectors import IndexUnavailable

    did, jid = create(context)
    index = context[2]
    original = index.verify

    def fail(*args):
        raise IndexUnavailable("simulated verification failure")

    monkeypatch.setattr(index, "verify", fail)
    assert lifecycle.run_job(jid) == "QUEUED"
    assert states(context, did, jid) == ("PENDING", "QUEUED", 1)
    monkeypatch.setattr(index, "verify", original)
    assert lifecycle.run_job(jid) == "SUCCEEDED"
    assert states(context, did, jid) == ("READY", "SUCCEEDED", 2)
    assert index.count(context[4], did) == 1


def test_delete_while_processing_fences_worker(context):
    did, jid = create(context)
    claim = lifecycle.claim_job(jid)
    factory, _, _, uid, wid = context
    with factory() as db:
        phase4.request_document_deletion(db, uid, wid, did)
    with factory() as db, db.begin(), pytest.raises(lifecycle.StaleClaim):
        lifecycle.require_claim(db, claim)
    assert lifecycle.purge_document(wid, did) == "DELETED"


def test_job_status_tenant_access(context):
    from app.api.v1.endpoints.jobs import get_job, list_jobs
    from app.schemas.phase4 import Pagination

    did, jid = create(context)
    factory, _, _, uid, wid = context
    with factory() as db:
        assert get_job(wid, jid, db, uid).id == jid
        assert list_jobs(wid, db, uid, Pagination()).total == 1
        with db.begin():
            outsider = User(
                email=f"{uuid4().hex}@example.test",
                full_name="Outsider",
                password_hash="synthetic",
                is_active=True,
            )
            db.add(outsider)
            db.flush()
            outsider_id = outsider.id
        with pytest.raises(phase4.NotFound):
            get_job(wid, jid, db, outsider_id)
