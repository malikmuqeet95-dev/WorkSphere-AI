"""Each connection explicitly publishes one selected source into one workspace."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter
from pydantic import Field, SecretStr
from sqlalchemy import select, text

from app.api.v1.http_security import Actor, ApiProblem, Db, SecureRoute
from app.ingestion.connectors import binding, cipher
from app.models.entities import Connector
from app.schemas.workspace import Input
from app.services import workspace as workspace_service

router = APIRouter(
    prefix="/workspaces/{wid}/connectors", route_class=SecureRoute, tags=["connectors"]
)


class Connect(Input):
    provider: Literal["drive", "notion"]
    remote_id: str = Field(pattern="^[a-zA-Z0-9_-]{5,160}$")
    credential: SecretStr = Field(min_length=10, max_length=10000)
    scheduled: bool = False
    publish_to_workspace: Literal[True]


def require_schema(db):
    if not db.scalar(text("SELECT to_regclass('public.connectors') IS NOT NULL")):
        raise ApiProblem(503, "CONNECTORS_MIGRATION", "Upgrade the workspace database.")


def view(row):
    return {
        k: getattr(row, k)
        for k in (
            "id",
            "provider",
            "remote_id",
            "revision",
            "document_id",
            "status",
            "scheduled",
            "next_run",
            "updated_at",
            "failures",
        )
    }


@router.get("")
def sources(wid: UUID, actor: Actor, db: Db):
    with db.begin():
        workspace_service.access(db, actor, wid, admin=True)
        require_schema(db)
        return [
            dict(view(r), owned=r.owner_id == actor)
            for r in db.scalars(select(Connector).where(Connector.workspace_id == wid))
        ]


@router.post("", status_code=202)
def connect(wid: UUID, data: Connect, db: Db, actor: Actor):
    with db.begin():
        workspace_service.access(db, actor, wid, admin=True, lock=True)
        require_schema(db)
        remote = data.remote_id
        if data.provider == "notion":
            try:
                remote = str(UUID(remote))
            except ValueError:
                raise ApiProblem(
                    422, "INVALID_PAGE", "Enter a Notion page ID."
                ) from None
        if db.scalar(
            select(Connector.id).where(
                Connector.workspace_id == wid,
                Connector.provider == data.provider,
                Connector.remote_id == remote,
            )
        ):
            raise workspace_service.Conflict()
        row = Connector(
            id=uuid4(),
            workspace_id=wid,
            owner_id=actor,
            provider=data.provider,
            remote_id=remote,
            scheduled=data.scheduled,
            next_run=datetime.now(UTC),
            status="QUEUED",
        )
        try:
            row.sealed = (
                cipher()
                .encrypt(binding(row) + data.credential.get_secret_value().encode())
                .decode()
            )
        except (KeyError, ValueError):
            raise ApiProblem(
                503, "CONNECTORS_DISABLED", "Connector encryption is not configured."
            ) from None
        db.add(row)
        workspace_service.audit(db, actor, wid, "CONNECTOR_ADDED", "connector", row.id)
        db.flush()
        return view(row)


def authorized(db, actor, wid, cid):
    workspace_service.access(db, actor, wid, admin=True, lock=True)
    require_schema(db)
    row = db.scalar(
        select(Connector)
        .where(Connector.workspace_id == wid, Connector.id == cid)
        .with_for_update()
    )
    if not row:
        raise workspace_service.NotFound()
    return row


@router.post("/{cid}/sync", status_code=202)
def sync(wid: UUID, cid: UUID, actor: Actor, db: Db):
    with db.begin():
        row = authorized(db, actor, wid, cid)
        if row.owner_id != actor:
            raise workspace_service.Forbidden()
        if row.status in {"SYNCING", "QUEUED", "RETRY"}:
            raise workspace_service.Conflict()
        row.status = "QUEUED"
        row.failures = 0
        row.next_run = datetime.now(UTC)
        workspace_service.audit(db, actor, wid, "SYNC_REQUESTED", "connector", cid)
        return view(row)


@router.delete("/{cid}")
def disconnect(wid: UUID, cid: UUID, actor: Actor, db: Db):
    with db.begin():
        db.delete(authorized(db, actor, wid, cid))
        workspace_service.audit(db, actor, wid, "CONNECTOR_REMOVED", "connector", cid)
        return {"disconnected": True}
