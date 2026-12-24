"""Stable Phase 7 queue name; now runs the complete pipeline."""

import logging
from uuid import UUID

from app.ingestion.celery_app import celery_app
from app.ingestion.lifecycle import purge_document, run_job
from app.ingestion.reconcile import reconcile
from app.ingestion.settings import TASK

logger = logging.getLogger(__name__)


@celery_app.task(name=TASK)
def parse_task(job_id: str):
    try:
        status = run_job(UUID(job_id))
        logger.info("Phase 7 ingestion result: %s", status)
    except Exception:
        logger.error(
            "Ingestion task unavailable; scheduled reconciliation will recover"
        )
        raise RuntimeError("Ingestion task unavailable") from None


@celery_app.task(name="worksphere.phase7.delete")
def delete_task(wid: str, did: str):
    try:
        logger.info("Phase 7 cleanup result: %s", purge_document(UUID(wid), UUID(did)))
    except Exception:
        logger.warning("Document cleanup deferred for reconciliation")
        raise RuntimeError("Document cleanup unavailable") from None


@celery_app.task(name="worksphere.phase7.reconcile")
def reconcile_task():
    try:
        reconcile()
    except Exception:
        logger.warning("Ingestion reconciliation deferred")
