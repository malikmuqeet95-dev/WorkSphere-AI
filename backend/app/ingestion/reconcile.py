"""Bounded recovery sweep and deletion intents; never operates on unscoped IDs."""

import logging
from datetime import UTC, datetime

from sqlalchemy import and_, or_, select

from app.db.session import get_session_factory
from app.ingestion.dispatch import STALE_PUBLICATION, job_query, publish_job
from app.models.entities import Document, IngestionJob

logger = logging.getLogger(__name__)


def reconcile():
    from app.ingestion.lifecycle import purge_document

    current = datetime.now(UTC)
    with get_session_factory()() as db, db.begin():
        queued = db.execute(
            job_query()
            .where(
                Document.index_generation == IngestionJob.index_generation,
                or_(
                    and_(IngestionJob.status == "QUEUED", Document.status == "PENDING"),
                    and_(
                        IngestionJob.status == "RUNNING",
                        Document.status == "PROCESSING",
                        IngestionJob.lease_expires_at <= current,
                    ),
                ),
                or_(
                    IngestionJob.published_at.is_(None),
                    IngestionJob.published_at <= current - STALE_PUBLICATION,
                ),
            )
            .order_by(IngestionJob.created_at)
            .limit(100)
        ).all()
        job_ids = [job.id for job, _ in queued]
        pending_deletes = db.execute(
            select(Document.workspace_id, Document.id)
            .where(Document.status == "DELETING")
            .order_by(Document.updated_at)
            .limit(20)
        ).all()
    published = deleted = failures = 0
    for jid in job_ids:
        try:
            published += bool(publish_job(jid))
        except Exception:
            failures += 1
    for wid, did in pending_deletes:
        try:
            deleted += purge_document(wid, did) == "DELETED"
        except Exception:
            failures += 1
    logger.info(
        "Recovery sweep: published=%s deleted=%s deferred=%s",
        published,
        deleted,
        failures,
    )
    return published, deleted, failures
