"""Authenticated workflow authoring, execution and explicit human decisions."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import Field
from sqlalchemy import select, text

from app.agents import automation as auto
from app.agents import business, mcp, schedules
from app.agents.automation import Row, add, now, owned
from app.agents.contracts import ToolScope
from app.agents.studio import Plan
from app.api.v1.http_security import Actor, ApiProblem, Db, SecureRoute
from app.db.session import get_session_factory
from app.llm.config import get_llm_settings
from app.schemas.workspace import Input
from app.services import workspace as workspace_service

router = APIRouter(
    prefix="/workspaces/{wid}/studio", route_class=SecureRoute, tags=["automation"]
)


class Decision(Input):
    choice: Literal["approve", "reject"]
    digest: str = Field(pattern="^[0-9a-f]{64}$")


class Read(Input):
    number: int = Field(default=1, ge=1, le=99999999, strict=True)
    call: mcp.Call | None = None


def view(db, row):
    data = {k: v for k, v in row.data.items() if k not in {"sealed", "lease"}}
    if row.kind == "run" and not auto.fresh(db, row):
        data = {
            "error": "STALE_EVIDENCE",
            "trace": data.get("trace", []),
            "events": data.get("events", []),
        }
    return dict(
        id=row.id,
        status=row.status,
        data=data,
        kind=row.kind,
        due=row.due,
        created=row.created_at,
    )


@router.get("")
def overview(db: Db, actor: Actor, wid: UUID):
    with db.begin():
        workspace_service.access(db, actor, wid)
        if not db.scalar(text("SELECT to_regclass('public.automations') IS NOT NULL")):
            raise ApiProblem(503, "STUDIO_MIGRATION", "Upgrade the workspace database.")
        admin = workspace_service.repo.membership(db, wid, actor).role == "ADMIN"

        def rows(kind):
            filters = [Row.workspace_id == wid, Row.kind == kind]
            if not admin or kind not in {"run", "version"}:
                filters.append(Row.owner_id == actor)
            elif kind == "run":
                filters.append((Row.owner_id == actor) | (Row.status == "PENDING"))
            return [
                dict(view(db, r), mine=r.owner_id == actor)
                for r in db.scalars(
                    select(Row)
                    .where(*filters)
                    .order_by(Row.created_at.desc())
                    .limit(40)
                )
            ]

        return {
            kind: rows(kind)
            for kind in ("version", "run", "channel", "schedule", "notice")
        }


@router.post("/preview")
def preview(db: Db, actor: Actor, wid: UUID, plan: Plan):
    with db.begin():
        workspace_service.access(db, actor, wid, workflow=True)
        if plan.channel:
            ch = business.channel(db, wid, actor, plan.channel)
            if ch.data["provider"] == "mcp" or (
                plan.nodes[-2].op == "notification"
                and ch.data["provider"] not in ("email", "slack")
            ):
                raise workspace_service.Conflict()
        for did in plan.documents:
            d = workspace_service.require_document(db, wid, did)
            if d.status != "READY" or not d.is_current:
                raise workspace_service.Conflict()
        return {
            "steps": [n.op for n in plan.nodes],
            "requires_approval": any(n.op == "approval" for n in plan.nodes),
            "effects": 0,
        }


@router.post("/versions")
def save(db: Db, actor: Actor, wid: UUID, plan: Plan):
    preview(db, actor, wid, plan)
    with db.begin():
        workspace_service.access(db, actor, wid, workflow=True, lock=True)
        previous = db.scalar(
            select(Row)
            .where(
                Row.workspace_id == wid,
                Row.kind == "version",
                Row.owner_id == actor,
                Row.data["plan"]["name"].astext == plan.name,
            )
            .order_by(Row.created_at.desc())
            .limit(1)
        )
        number = previous.data["number"] + 1 if previous else 1
        row = add(
            db,
            wid,
            actor,
            "version",
            "DRAFT",
            dict(plan=plan.model_dump(mode="json"), number=number),
        )
        workspace_service.audit(db, actor, wid, "STUDIO_DRAFT", "automation", row.id)
        return view(db, row)


@router.post("/versions/{vid}/publish")
def publish(db: Db, actor: Actor, wid: UUID, vid: UUID):
    with db.begin():
        workspace_service.access(db, actor, wid, admin=True, lock=True)
        row = db.get(Row, vid, with_for_update=True)
        if (
            not row
            or row.workspace_id != wid
            or row.kind != "version"
            or row.status != "DRAFT"
        ):
            raise workspace_service.Conflict()
        Plan.model_validate(row.data["plan"])
        row.status = "PUBLISHED"
        workspace_service.audit(
            db, actor, wid, "STUDIO_PUBLISHED", "automation", row.id
        )
        return view(db, row)


@router.post("/runs")
def run(db: Db, actor: Actor, wid: UUID, args: auto.Launch):
    with db.begin():
        workspace_service.access(db, actor, wid, workflow=True, lock=True)
        row = auto.enqueue(db, wid, actor, args)
        rid = row.id
    auto.process(get_session_factory(), wid, actor, rid)
    with db.begin():
        workspace_service.access(db, actor, wid)
        return view(db, owned(db, wid, actor, rid, "run"))


@router.post("/runs/{rid}/decision")
def decide(actor: Actor, wid: UUID, rid: UUID, data: Decision):
    return {
        "status": auto.decide(
            get_session_factory(), wid, actor, rid, data.choice, data.digest
        )
    }


class Receipt(Input):
    reference: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
    digest: str = Field(pattern="^[0-9a-f]{64}$")


@router.post("/runs/{rid}/reconcile")
def reconcile(db: Db, actor: Actor, wid: UUID, rid: UUID, data: Receipt):
    def check():
        workspace_service.access(db, actor, wid, admin=True, lock=True)
        row = owned(db, wid, actor, rid, "run")
        if (
            row.status != "UNCERTAIN"
            or auto.digest(row.data["action"]) != data.digest
            or row.data["digest"] != data.digest
        ):
            raise workspace_service.Conflict()
        channel = business.channel(db, wid, actor, row.data["action"]["channel"])
        return row, channel

    with db.begin():
        row, ch = check()
        action = row.data["action"]
        secret = business.token(ch)
    try:
        confirmed = business.reconcile(action, secret, data.reference)
    except Exception:
        confirmed = False
    with db.begin():
        row, _ = check()
        if confirmed:
            workspace_service.audit(
                db, actor, wid, "STUDIO_RECONCILED", "automation", rid
            )
            auto.transition(db, row, "COMPLETED", actor, reference=data.reference)
        else:
            workspace_service.audit(
                db, actor, wid, "RECEIPT_UNVERIFIED", "automation", rid
            )
        return {"status": row.status}


@router.post("/runs/{rid}/{command}")
def control(
    db: Db, actor: Actor, wid: UUID, rid: UUID, command: Literal["retry", "cancel"]
):
    with db.begin():
        workspace_service.access(db, actor, wid, workflow=True, lock=True)
        row = owned(db, wid, actor, rid, "run")
        if (
            command == "retry"
            and row.status == "FAILED"
            and row.data["attempt"] < 3
            and "action" not in row.data
        ):
            row.due = now()
            auto.transition(db, row, "QUEUED", error=None, failed_node=None)
        elif command == "cancel" and row.status in {"RUNNING", "PENDING", "QUEUED"}:
            auto.transition(db, row, "CANCELLED")
        else:
            raise workspace_service.Conflict()
        return view(db, row)


@router.post("/schedules")
def schedule(db: Db, actor: Actor, wid: UUID, rule: schedules.Schedule):
    with db.begin():
        workspace_service.access(db, actor, wid, workflow=True, lock=True)
        version = owned(db, wid, actor, rule.version, "version")
        if version.status != "PUBLISHED":
            raise workspace_service.Conflict()
        if version.data["plan"]["channel"]:
            c = business.channel(db, wid, actor, version.data["plan"]["channel"])
            if c.data["provider"] == "calendar":
                raise workspace_service.Conflict()
        if rule.trigger == "event" and any(
            n["op"] == "internal" for n in version.data["plan"]["nodes"]
        ):
            raise workspace_service.Conflict()
        data = rule.model_dump(mode="json")
        key = auto.digest([str(actor), data])
        if db.scalar(
            select(Row.id).where(
                Row.workspace_id == wid, Row.kind == "schedule", Row.key == key
            )
        ):
            raise workspace_service.Conflict()
        row = add(
            db,
            wid,
            actor,
            "schedule",
            "ENABLED",
            {"rule": data, "since": now().isoformat()},
            key,
            schedules.next_due(rule, now()),
        )
        workspace_service.audit(
            db, actor, wid, "STUDIO_SCHEDULED", "automation", row.id
        )
        return view(db, row)


@router.post("/schedules/{sid}/{command}")
def toggle(
    db: Db, actor: Actor, wid: UUID, sid: UUID, command: Literal["enable", "disable"]
):
    with db.begin():
        workspace_service.access(db, actor, wid, workflow=True, lock=True)
        row = owned(db, wid, actor, sid, "schedule")
        row.status = "ENABLED" if command == "enable" else "DISABLED"
        row.data = {**row.data, "since": now().isoformat()}
        row.due = schedules.next_due(
            schedules.Schedule.model_validate(row.data["rule"]), now()
        )
        workspace_service.audit(
            db, actor, wid, "SCHEDULE_" + row.status, "automation", row.id
        )
        return view(db, row)


@router.post("/channels")
def grant(db: Db, actor: Actor, wid: UUID, args: business.Grant):
    with db.begin():
        workspace_service.access(db, actor, wid, admin=True, lock=True)
        data = args.model_dump(exclude={"credential"})
        if args.provider == "mcp":
            try:
                data["destination"] = mcp.endpoint(wid)
            except Exception:
                raise workspace_service.Conflict() from None
        row = add(db, wid, actor, "channel", "ACTIVE", data)
        row.data = {
            **data,
            "sealed": business.seal(row, args.credential.get_secret_value()),
        }
        workspace_service.audit(
            db, actor, wid, "STUDIO_CONNECTED", "automation", row.id
        )
        return view(db, row)


@router.delete("/channels/{cid}")
def revoke(db: Db, actor: Actor, wid: UUID, cid: UUID):
    with db.begin():
        workspace_service.access(db, actor, wid, admin=True, lock=True)
        row = business.channel(db, wid, actor, cid)
        row.status = "REVOKED"
        row.data = {"provider": row.data["provider"]}
        workspace_service.audit(db, actor, wid, "STUDIO_REVOKED", "automation", cid)
        return {"status": row.status}


@router.post("/channels/{cid}/read")
def inspect(db: Db, actor: Actor, wid: UUID, cid: UUID, args: Read):
    with db.begin():
        workspace_service.access(db, actor, wid, admin=True, lock=True)
        row = business.channel(db, wid, actor, cid)
        secret = business.token(row)
        data = row.data
        workspace_service.audit(
            db, actor, wid, "STUDIO_READ_ATTEMPT", "automation", cid
        )
    try:
        if data["provider"] == "mcp":
            if mcp.endpoint(wid) != data["destination"]:
                raise ValueError
            result = mcp.remote(data["destination"], secret, data["tools"], args.call)
        else:
            result = business.read(data, secret, args.number)
    except Exception:
        result = None
    with db.begin():
        business.channel(db, wid, actor, cid)
        workspace_service.audit(
            db,
            actor,
            wid,
            "STUDIO_READ_OK" if result else "STUDIO_READ_FAILED",
            "automation",
            cid,
        )
    if result is None:
        raise workspace_service.Conflict()
    return result


@router.post("/mcp")
def server(db: Db, actor: Actor, wid: UUID, rpc: mcp.Rpc, request: Request):
    if request.headers.get("origin"):
        raise workspace_service.Forbidden()
    with db.begin():
        workspace_service.access(db, actor, wid, workflow=True)

    def execute(call):
        return mcp.invoke(
            get_session_factory(), ToolScope(actor, wid), get_llm_settings(), call
        )

    result = mcp.respond(rpc, execute)
    if rpc.method == "tools/call":
        with db.begin():
            workspace_service.access(db, actor, wid, workflow=True)
            workspace_service.audit(
                db,
                actor,
                wid,
                "MCP_FAILED" if "error" in result else "MCP_READ",
                "workspace",
                wid,
            )
    return result if result else Response(status_code=202)
