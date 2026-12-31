"""Durable bounded sync. Claim before remote IO, reauthorize before registration."""

import hashlib
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from cryptography.fernet import Fernet
from sqlalchemy import or_, select

from app.db.session import get_session_factory
from app.ingestion import providers, service
from app.ingestion.validation import FileRejected
from app.models.entities import Connector
from app.services import workspace as workspace_service


def cipher():
    return Fernet(os.environ["WS_CONNECTOR_KEY"].encode())


def binding(row):
    return (
        f"{row.id}:{row.workspace_id}:{row.owner_id}:{row.provider}:{row.remote_id}:"
    ).encode()


def snapshot(db, row):
    workspace_service.access(db, row.owner_id, row.workspace_id, admin=True)
    if row.document_id:
        doc = workspace_service.require_document(db, row.workspace_id, row.document_id)
        if doc.status != "READY" or not doc.is_current:
            raise providers.SyncFailure("CHECK_DOCUMENT")
        return doc.sha256
    return None


def sync_one(factory):
    now = datetime.now(UTC)
    with factory() as db, db.begin():
        row = db.scalar(
            select(Connector)
            .where(
                Connector.next_run <= now,
                or_(
                    Connector.status.in_(["QUEUED", "SYNCING", "RETRY"]),
                    Connector.scheduled,
                ),
            )
            .order_by(Connector.next_run)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return False
        row.lease = uuid4()
        row.status = "SYNCING"
        row.next_run = now + timedelta(minutes=10)
        db.flush()
        db.expunge(row)
    result = None
    state = "UNCHANGED"
    revision = row.revision
    try:
        with factory() as db, db.begin():
            sha = snapshot(db, row)
        secret = cipher().decrypt(row.sealed.encode())
        prefix = binding(row)
        if not secret.startswith(prefix):
            raise providers.SyncFailure("CHECK_ACCESS")
        remote = providers.fetch(
            row.provider, secret[len(prefix) :].decode(), row.remote_id, row.revision
        )
        if remote:
            revision, name, data = remote
            if hashlib.sha256(data).hexdigest() != sha:
                with factory() as db:
                    result = service.upload(
                        db,
                        row.owner_id,
                        row.workspace_id,
                        name,
                        data,
                        row.document_id,
                        source=(row.id, row.lease, revision),
                    )
                state = "SUBMITTED"
    except providers.SyncFailure as exc:
        state = exc.args[0]
    except (
        workspace_service.NotFound,
        workspace_service.Forbidden,
        workspace_service.Unauthorized,
        ValueError,
        KeyError,
    ):
        state = "CHECK_ACCESS"
    except FileRejected:
        state = "REJECTED"
    except workspace_service.Conflict:
        state = "DUPLICATE_OR_CHANGED"
    except Exception:
        state = "PROVIDER_ERROR"
    with factory() as db, db.begin():
        current = db.get(Connector, row.id, with_for_update=True)
        if not current or current.lease != row.lease:
            return True
        current.lease = None
        current.status = state
        if state in {"SUBMITTED", "UNCHANGED"}:
            current.failures = 0
            current.revision = revision
            if result:
                current.document_id = result.document_id
            current.next_run = now + timedelta(hours=1)
        else:
            current.failures += 1
            if state in {"PROVIDER_ERROR", "SOURCE_CHANGED"} and current.failures < 3:
                current.status = "RETRY"
            else:
                current.scheduled = False
                from app.agents.automation import notify

                notify(db, current, "SYNC_FAILED")
            current.next_run = now + timedelta(minutes=2 * min(current.failures, 10))
        workspace_service.audit(
            db,
            row.owner_id,
            row.workspace_id,
            "SYNC_" + current.status,
            "connector",
            row.id,
        )
    return True


def sweep():
    factory = get_session_factory()
    for _ in range(2):
        if not sync_one(factory):
            break
