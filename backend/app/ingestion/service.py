"""Bridge authenticated HTTP upload and existing transactional metadata service."""

import logging

from app.ingestion.settings import MAX_FILE
from app.ingestion.storage import ObjectStore, StorageUnavailable, original_key
from app.ingestion.validation import validate_upload
from app.services import workspace as workspace_service

logger = logging.getLogger(__name__)


def upload(db, actor, wid, filename, data, previous=None, *, source=None):
    with db.begin():
        workspace_service.access(db, actor, wid, edit=True)
    receipt = validate_upload(filename, data)
    store = ObjectStore()
    key = original_key(wid, receipt.document_id)
    store.put(key, data, receipt.mime_type)
    try:
        result = workspace_service.register_uploaded_document(
            db,
            actor,
            wid,
            receipt,
            **({"previous": previous} if previous else {}),
            **({"source": source} if source else {}),
        )
    except (
        workspace_service.Conflict,
        workspace_service.Forbidden,
        workspace_service.NotFound,
        workspace_service.Unauthorized,
    ):
        try:
            store.delete(key)
        except StorageUnavailable:
            logger.warning("Upload compensation failed; orphan reconciliation required")
        raise
    # Unknown transaction outcome must not delete an object possibly committed in PG.
    from app.ingestion.dispatch import publish_job

    try:
        publish_job(result.job_id)
    except Exception:
        logger.warning("Job publication deferred; durable queued record retained")
    return result


def download(db, actor, wid, did):
    with db.begin():
        workspace_service.access(db, actor, wid)
        doc = workspace_service.require_document(db, wid, did)
        if doc.status == "DELETING":
            raise workspace_service.NotFound("Document not found")
        name, key, size, sha = doc.filename, doc.storage_key, doc.size_bytes, doc.sha256
    data = ObjectStore().get(key, limit=MAX_FILE, expected_size=size, expected_sha=sha)
    # Membership or document metadata may change while object storage is read.
    # Never hold a database lock during remote IO; reacquire before disclosure.
    with db.begin():
        workspace_service.access(db, actor, wid, lock=True)
        current = workspace_service.require_document(db, wid, did)
        if current.status == "DELETING" or (
            current.filename,
            current.storage_key,
            current.size_bytes,
            current.sha256,
        ) != (name, key, size, sha):
            raise workspace_service.NotFound("Document not found")
    return name, data
