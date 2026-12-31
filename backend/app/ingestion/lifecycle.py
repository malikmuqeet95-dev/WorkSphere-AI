"""Durable SQL leases and scoped cross-store ingestion, with retry fencing."""

import json
import logging
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import delete, select, update
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import get_session_factory
from app.ingestion.chunking import configured_chunks as chunk_units
from app.ingestion.dispatch import job_query
from app.ingestion.embeddings import (
    BATCH_SIZE,
    EMBEDDING_VERSION,
    ModelUnavailable,
    get_encoder,
)
from app.ingestion.parsers import ParseRejected, parse
from app.ingestion.settings import MAX_ARTIFACT, MAX_FILE
from app.ingestion.storage import ObjectStore, StorageUnavailable, parsed_key
from app.ingestion.vectors import IndexUnavailable, VectorIndex
from app.models.entities import (
    AuditLog,
    Document,
    DocumentChunk,
    IngestionJob,
    MessageCitation,
    Workspace,
)

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
LEASE = timedelta(minutes=30)


@dataclass(frozen=True)
class Claim:
    jid: UUID
    wid: UUID
    did: UUID
    generation: int
    token: UUID
    filename: str
    mime: str
    key: str
    size: int
    sha: str


class StaleClaim(Exception):
    pass


def now():
    return datetime.now(UTC)


def expired(job, current):
    return job.status == "RUNNING" and job.lease_expires_at <= current


def clear_lease(job):
    job.lease_token = None
    job.lease_expires_at = None


def terminal(job, doc, code):
    job.status = "FAILED"
    job.error_code = code
    job.error_message = "Document processing failed. Retry or replace the file."
    job.finished_at = now()
    clear_lease(job)
    doc.status = "FAILED"


def lock_workspace(db, wid):
    return db.scalar(select(Workspace.id).where(Workspace.id == wid).with_for_update())


def locked_pair(db, jid):
    wid = db.scalar(select(IngestionJob.workspace_id).where(IngestionJob.id == jid))
    if wid is None or lock_workspace(db, wid) is None:
        return None
    return db.execute(job_query().where(IngestionJob.id == jid)).one_or_none()


def claim_job(jid):
    with get_session_factory()() as db, db.begin():
        pair = locked_pair(db, jid)
        if pair is None:
            return None
        job, doc = pair
        current = now()
        if doc.index_generation != job.index_generation:
            return None
        if not (
            (job.status == "QUEUED" and doc.status == "PENDING")
            or (expired(job, current) and doc.status == "PROCESSING")
        ):
            return None
        if job.attempt_count >= MAX_ATTEMPTS:
            terminal(job, doc, "ATTEMPT_LIMIT")
            return None
        job.status, doc.status = "RUNNING", "PROCESSING"
        job.attempt_count += 1
        job.error_code = job.error_message = None
        job.lease_token = uuid4()
        job.lease_expires_at = current + LEASE
        job.started_at = job.started_at or current
        return Claim(
            jid,
            doc.workspace_id,
            doc.id,
            doc.index_generation,
            job.lease_token,
            doc.filename,
            doc.mime_type,
            doc.storage_key,
            doc.size_bytes,
            doc.sha256,
        )


def require_claim(db, claim):
    pair = locked_pair(db, claim.jid)
    if pair is not None:
        job, doc = pair
        if (
            doc.workspace_id == claim.wid
            and doc.id == claim.did
            and doc.index_generation == job.index_generation == claim.generation
            and doc.status == "PROCESSING"
            and job.status == "RUNNING"
            and job.lease_token == claim.token
            and job.lease_expires_at > now()
        ):
            return job, doc
    raise StaleClaim


def clear_chunks(db, wid, did):
    ids = select(DocumentChunk.id).where(
        DocumentChunk.workspace_id == wid, DocumentChunk.document_id == did
    )
    db.execute(
        update(MessageCitation)
        .where(MessageCitation.workspace_id == wid, MessageCitation.chunk_id.in_(ids))
        .values(chunk_id=None, is_valid=False)
    )
    db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.workspace_id == wid, DocumentChunk.document_id == did
        )
    )


def artifact_for(claim, units, code=None):
    data = {
        "format": 1,
        "job_id": str(claim.jid),
        "workspace_id": str(claim.wid),
        "document_id": str(claim.did),
        "index_generation": claim.generation,
        "source_sha256": claim.sha,
        "status": "FAILED" if code else "PARSED",
        "units": [asdict(unit) for unit in units],
    }
    if code:
        data["error_code"] = code
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    if len(body) > MAX_ARTIFACT:
        raise ParseRejected("ARTIFACT_LIMIT")
    return body


def process(claim):
    store = ObjectStore()
    raw = store.get(
        claim.key, limit=MAX_FILE, expected_size=claim.size, expected_sha=claim.sha
    )
    units = parse(claim.filename, raw)
    artifact = artifact_for(claim, units)
    encoder = get_encoder()
    chunks = chunk_units(
        units,
        encoder.tokenizer,
        claim.did,
        claim.generation,
        claim.filename,
        claim.mime,
        claim.sha,
    )
    index = VectorIndex()
    index.ensure()
    with get_session_factory()() as db, db.begin():
        require_claim(db, claim)
        store.put(
            parsed_key(claim.wid, claim.did, claim.generation),
            artifact,
            "application/json",
        )
        index.delete_document(claim.wid, claim.did)
        clear_chunks(db, claim.wid, claim.did)
    for start in range(0, len(chunks), BATCH_SIZE):
        batch = chunks[start : start + BATCH_SIZE]
        vectors = encoder.encode([chunk.text for chunk in batch])
        with get_session_factory()() as db, db.begin():
            require_claim(db, claim)
            index.write(claim.wid, claim.did, claim.generation, batch, vectors)
    with get_session_factory()() as db, db.begin():
        job, doc = require_claim(db, claim)
        index.verify(claim.wid, claim.did, claim.generation, [c.id for c in chunks])
        for chunk in chunks:
            db.add(
                DocumentChunk(
                    id=chunk.id,
                    workspace_id=claim.wid,
                    document_id=claim.did,
                    chunk_index=chunk.index,
                    content=chunk.text,
                    token_count=chunk.token_count,
                    source_locator=chunk.locator,
                    metadata_=chunk.metadata,
                    index_generation=claim.generation,
                    embedding_version=EMBEDDING_VERSION,
                )
            )
        db.flush()
        job.status = "SUCCEEDED"
        job.finished_at = now()
        clear_lease(job)
        if not doc.is_current:
            active = db.scalar(
                select(Document)
                .where(
                    Document.workspace_id == claim.wid,
                    Document.series_id == doc.series_id,
                    Document.is_current.is_(True),
                )
                .with_for_update()
            )
            if not active or active.status != "READY" or active.version >= doc.version:
                raise StaleClaim
            active.is_current = False
            db.flush()
            doc.is_current = True
        doc.status = "READY"
        db.add(
            AuditLog(
                workspace_id=claim.wid,
                action="DOCUMENT_INGESTED",
                resource_type="document",
                resource_id=claim.did,
                metadata_={"chunks": len(chunks), "generation": claim.generation},
            )
        )
    return "SUCCEEDED"


def fail_claim(claim, code, transient):
    try:
        with get_session_factory()() as db, db.begin():
            job, doc = require_claim(db, claim)
            if transient and job.attempt_count < MAX_ATTEMPTS:
                job.status, doc.status = "QUEUED", "PENDING"
                job.error_code = code
                job.error_message = "Temporary processing failure; retry queued."
                job.published_at = None
                clear_lease(job)
                return "QUEUED"
            # Non-READY partial vectors are never eligible retrieval candidates.
            # Best-effort cleanup; deletion/reprocessing also removes them.
            try:
                VectorIndex().delete_document(claim.wid, claim.did)
            except Exception:
                logger.warning("Non-ready vector cleanup deferred")
            clear_chunks(db, claim.wid, claim.did)
            terminal(job, doc, code)
            return "FAILED"
    except StaleClaim:
        return "SKIPPED"


def run_job(jid):
    claim = claim_job(jid)
    if claim is None:
        return "SKIPPED"
    try:
        return process(claim)
    except StaleClaim:
        return "SKIPPED"
    except ParseRejected as exc:
        return fail_claim(
            claim, exc.code, exc.code in {"OCR_TIMEOUT", "OCR_UNAVAILABLE"}
        )
    except (
        StorageUnavailable,
        ModelUnavailable,
        IndexUnavailable,
        SQLAlchemyError,
        SoftTimeLimitExceeded,
    ):
        return fail_claim(claim, "TRANSIENT_DEPENDENCY", True)
    except Exception:
        # Do not expose raw document text, DB bind parameters or credentials.
        return fail_claim(claim, "INGESTION_ERROR", False)


def purge_document(wid, did):
    """Delete only an existing DELETING document, under the same fencing lock."""
    with get_session_factory()() as db, db.begin():
        if lock_workspace(db, wid) is None:
            return "SKIPPED"
        doc = db.scalar(
            select(Document).where(Document.workspace_id == wid, Document.id == did)
        )
        if doc is None or doc.status != "DELETING":
            return "SKIPPED"
        VectorIndex().delete_document(wid, did)
        ObjectStore().delete_prefix(f"workspaces/{wid}/documents/{did}/")
        clear_chunks(db, wid, did)
        db.execute(
            delete(IngestionJob).where(
                IngestionJob.workspace_id == wid, IngestionJob.document_id == did
            )
        )
        db.add(
            AuditLog(
                workspace_id=wid,
                action="DOCUMENT_DELETED",
                resource_type="document",
                resource_id=did,
                metadata_={},
            )
        )
        db.delete(doc)
    return "DELETED"
