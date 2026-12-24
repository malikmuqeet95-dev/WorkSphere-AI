"""Publish after commit, including durable queued and expired-lease recovery."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db.session import get_session_factory
from app.ingestion.settings import QUEUE, TASK
from app.models.entities import Document, IngestionJob

STALE_PUBLICATION = timedelta(minutes=15)


def job_query():
    return select(IngestionJob, Document).join(
        Document,
        (Document.workspace_id == IngestionJob.workspace_id)
        & (Document.id == IngestionJob.document_id),
    )


def eligible(job, doc):
    current = datetime.now(UTC)
    return job.index_generation == doc.index_generation and (
        (job.status == "QUEUED" and doc.status == "PENDING")
        or (
            job.status == "RUNNING"
            and doc.status == "PROCESSING"
            and job.lease_expires_at <= current
        )
    )


def publish_job(job_id):
    from app.ingestion.celery_app import celery_app

    with get_session_factory()() as db, db.begin():
        pair = db.execute(job_query().where(IngestionJob.id == job_id)).one_or_none()
        if pair is None or not eligible(*pair):
            return False
        observed = (pair[0].status, pair[0].attempt_count, pair[0].lease_token)
    celery_app.send_task(TASK, args=[str(job_id)], queue=QUEUE, retry=False)
    with get_session_factory()() as db, db.begin():
        job = db.get(IngestionJob, job_id, with_for_update=True)
        if (
            job is not None
            and (job.status, job.attempt_count, job.lease_token) == observed
        ):
            job.published_at = datetime.now(UTC)
    return True


def publish_delete(wid, did):
    from app.ingestion.celery_app import celery_app

    celery_app.send_task(
        "worksphere.phase7.delete", args=[str(wid), str(did)], queue=QUEUE, retry=False
    )
