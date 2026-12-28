"""Bridge authenticated HTTP upload and existing transactional metadata service."""

import logging

from app.ingestion.settings import MAX_FILE
from app.ingestion.storage import ObjectStore, StorageUnavailable, original_key
from app.ingestion.validation import validate_upload
from app.services import phase4

logger = logging.getLogger(__name__)


def upload(db, actor, wid, filename, data):
    with db.begin():
        phase4.access(db, actor, wid, admin=True)
    receipt = validate_upload(filename, data)
    store = ObjectStore()
    key = original_key(wid, receipt.document_id)
    store.put(key, data, receipt.mime_type)
    try:
        result = phase4.register_uploaded_document(db, actor, wid, receipt)
    except (phase4.Conflict, phase4.Forbidden, phase4.NotFound, phase4.Unauthorized):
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
        phase4.access(db, actor, wid)
        doc = phase4.require_document(db, wid, did)
        if doc.status == "DELETING":
            raise phase4.NotFound("Document not found")
        name, key, size, sha = doc.filename, doc.storage_key, doc.size_bytes, doc.sha256
    data = ObjectStore().get(key, limit=MAX_FILE, expected_size=size, expected_sha=sha)
    # Membership or document metadata may change while object storage is read.
    # Never hold a database lock during remote IO; reacquire before disclosure.
    with db.begin():
        phase4.access(db, actor, wid, lock=True)
        current = phase4.require_document(db, wid, did)
        if current.status == "DELETING" or (
            current.filename,
            current.storage_key,
            current.size_bytes,
            current.sha256,
        ) != (name, key, size, sha):
            raise phase4.NotFound("Document not found")
    return name, data
