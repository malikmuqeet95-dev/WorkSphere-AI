"""Local operator CLI: scoped resume, status, index and deletion verification."""
import argparse
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.db.session import get_session_factory
from app.ingestion.dispatch import eligible, job_query, publish_job
from app.ingestion.embeddings import DIMENSION, EMBEDDING_VERSION
from app.ingestion.storage import ObjectStore
from app.ingestion.vectors import DENSE, SPARSE, VectorIndex
from app.models.entities import Document, DocumentChunk, IngestionJob
from sqlalchemy import select


def status(wid, resume):
    with get_session_factory()() as db, db.begin():
        docs = db.scalars(select(Document).where(Document.workspace_id == wid)
                          .order_by(Document.created_at)).all()
        jobs = db.execute(job_query().where(Document.workspace_id == wid)
                          .order_by(IngestionJob.created_at)).all()
        for doc in docs:
            print(f"{doc.id} | {doc.filename} | {doc.status} | generation={doc.index_generation}")
        ids = []
        for job, doc in jobs:
            print(f"  job={job.id} | document={doc.id} | {job.status} | attempts={job.attempt_count}")
            if eligible(job, doc):
                ids.append(job.id)
    if resume:
        published = sum(bool(publish_job(jid)) for jid in ids)
        print(f"[PASS] Published {published} eligible job(s); existing files preserved")


def verify(jid):
    with get_session_factory()() as db, db.begin():
        job, doc = db.execute(job_query().where(IngestionJob.id == jid)).one()
        if doc.status != "READY" or job.status != "SUCCEEDED" or job.index_generation != doc.index_generation:
            sys.exit(f"[WAIT/FAIL] Document={doc.status}, Job={job.status}, code={job.error_code or '-'}")
        chunks = db.scalars(select(DocumentChunk).where(
            DocumentChunk.workspace_id == doc.workspace_id,
            DocumentChunk.document_id == doc.id).order_by(DocumentChunk.chunk_index)).all()
        assert chunks
        assert all(c.index_generation == doc.index_generation and c.embedding_version == EMBEDDING_VERSION
                   and c.source_locator and 0 < c.token_count <= 510 for c in chunks)
        assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
        index = VectorIndex()
        index.verify(doc.workspace_id, doc.id, doc.index_generation, [c.id for c in chunks])
        point = index.client.retrieve(index.collection, [str(chunks[0].id)],
                                      with_vectors=True, with_payload=True)[0]
        assert isinstance(point.vector, dict) and len(point.vector[DENSE]) == DIMENSION
        assert SPARSE in point.vector
        print(f"Document: {doc.filename}")
        print(f"Document: {doc.status} | Job: {job.status} | Attempts: {job.attempt_count}")
        print(f"[PASS] PostgreSQL chunks: {len(chunks)}")
        print(f"[PASS] Qdrant points: {index.count(doc.workspace_id, doc.id)}")
        print(f"[PASS] Dense dimensions: {DIMENSION}, named sparse vector present")
        print("[PASS] Deterministic IDs, source locators, generation and embedding version match")


def verify_delete(wid, did):
    with get_session_factory()() as db, db.begin():
        for model in (Document, IngestionJob, DocumentChunk):
            condition = model.id == did if model is Document else model.document_id == did
            assert db.scalar(select(model.id).where(model.workspace_id == wid, condition).limit(1)) is None
    assert VectorIndex().count(wid, did) == 0
    store = ObjectStore()
    data = store.client.list_objects_v2(Bucket=store.bucket,
        Prefix=f"workspaces/{wid}/documents/{did}/", MaxKeys=1)
    assert not data.get("Contents")
    print("[PASS] Document, jobs, chunks, scoped vectors and storage objects removed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["status", "resume", "verify", "verify-delete"])
    parser.add_argument("--workspace-id", type=UUID)
    parser.add_argument("--job-id", type=UUID)
    parser.add_argument("--document-id", type=UUID)
    args = parser.parse_args()
    if args.action == "verify" and args.job_id:
        verify(args.job_id)
    elif args.action in {"status", "resume"} and args.workspace_id:
        status(args.workspace_id, args.action == "resume")
    elif args.action == "verify-delete" and args.workspace_id and args.document_id:
        verify_delete(args.workspace_id, args.document_id)
    else:
        parser.error("Provide the corresponding workspace, job or document UUID")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("[FAIL] Pipeline verification unavailable; inspect safe worker logs.")
