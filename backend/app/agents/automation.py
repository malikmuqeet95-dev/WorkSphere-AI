"""Postgres is authoritative. Never replay a claimed business effect."""

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from pydantic import AwareDatetime, Field
from sqlalchemy import event, select

from app.agents import business, studio
from app.agents import internal_requests as ir
from app.agents.contracts import AgentState, Text, ToolScope
from app.agents.workflow_contracts import InternalRequestDraft
from app.evaluation.observability import TraceSink, usage_record
from app.llm.config import get_llm_settings
from app.models.entities import AgentRun, Document, DocumentChunk
from app.models.entities import Automation as Row
from app.schemas.workspace import Input
from app.services import workspace as workspace_service


class Launch(Input):
    version: UUID
    instruction: Text
    key: UUID
    start: AwareDatetime | None = None
    reply: str | None = Field(None, max_length=160)


def now():
    return datetime.now(UTC)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def add(db, wid, owner, kind, status, data, key=None, due=None):
    row = Row(
        id=uuid4(),
        workspace_id=wid,
        owner_id=owner,
        key=key or str(uuid4()),
        kind=kind,
        status=status,
        data=data,
        due=due,
    )
    db.add(row)
    db.flush()
    return row


def owned(db, wid, owner, rid, kind):
    row = db.scalar(
        select(Row)
        .where(
            Row.workspace_id == wid,
            Row.id == rid,
            Row.owner_id == owner,
            Row.kind == kind,
        )
        .with_for_update()
    )
    if not row:
        raise workspace_service.NotFound()
    return row


def notify(db, row, status):
    add(
        db,
        row.workspace_id,
        row.owner_id,
        "notice",
        "NEW",
        {"event": status, "item": str(row.id)},
    )


def status_for_usage(row):
    return row.status == "PENDING" or (
        row.status == "COMPLETED" and "action" not in row.data
    )


def instrument(db, row):
    if os.getenv("WS_AUTOMATION_TRACING") != "1":
        return
    usage = row.data.get("usage") if status_for_usage(row) else None
    meta = {"status": row.status, **row.data["metrics"]}

    def emit(session):
        try:
            sink = TraceSink(True)
            with sink.span("workflow", "studio") as obs:
                sink.update(obs, meta=meta, usage=usage)
            sink.finish()
        except Exception:
            return

    event.listen(db, "after_commit", emit, once=True)


def transition(db, row, status, actor=None, **fields):
    row.status = status
    row.data = {
        **row.data,
        **fields,
        "events": [
            *row.data.get("events", []),
            {
                "status": status,
                "time": now().isoformat(),
                "by": str(actor or row.owner_id),
            },
        ],
    }
    trace = row.data.get("trace", [])
    if row.kind == "run":
        metrics = dict(
            steps=len(trace),
            calls=sum(t["calls"] for t in trace)
            + int(
                status in {"COMPLETED", "UNCERTAIN"} and bool(row.data.get("action"))
            ),
            ms=sum(t["ms"] for t in trace),
            retries=max(0, row.data["attempt"] - 1),
            matched=sum(t["agent"] == studio.TOOLS.get(t["node"]) for t in trace),
        )
        row.data = {**row.data, "metrics": metrics}
        instrument(db, row)
    workspace_service.audit(
        db,
        actor or row.owner_id,
        row.workspace_id,
        "STUDIO_" + status,
        "automation",
        row.id,
    )
    if status not in ("QUEUED", "RUNNING", "SENDING"):
        notify(db, row, status)


def enqueue(db, wid, actor, args):
    planrow = owned(db, wid, actor, args.version, "version")
    if planrow.status != "PUBLISHED":
        raise workspace_service.Conflict()
    plan = studio.Plan.model_validate(planrow.data["plan"])
    if plan.channel:
        business.channel(db, wid, actor, plan.channel)
    key = f"{actor}:{args.key}"
    data = args.model_dump(mode="json")
    existing = db.scalar(
        select(Row).where(Row.workspace_id == wid, Row.kind == "run", Row.key == key)
    )
    if existing:
        if existing.data["input"] != data:
            raise workspace_service.Conflict()
        return existing
    row = add(
        db,
        wid,
        actor,
        "run",
        "QUEUED",
        dict(input=data, plan=planrow.data["plan"], attempt=0),
        key,
        now(),
    )
    transition(db, row, "QUEUED")
    return row


def fresh(db, row):
    for finding in row.data.get("output", {}).get("findings", []):
        ref = finding["source"]
        d = db.get(Document, UUID(ref["document_id"]))
        c = db.get(DocumentChunk, UUID(ref["chunk_id"]))
        if (
            not d
            or d.workspace_id != row.workspace_id
            or not d.is_current
            or d.status != "READY"
            or d.index_generation != ref["index_generation"]
            or not c
            or c.document_id != d.id
            or c.index_generation != d.index_generation
            or not c.content.strip().startswith(finding["quote"])
        ):
            return False
    return True


def draft(db, row, output, plan, args):
    expiry = now() + timedelta(hours=24)
    row.due = expiry
    action = dict(
        id=str(row.id),
        actor=str(row.owner_id),
        workspace=str(row.workspace_id),
        version=str(args.version),
        operation=output.action,
        expires=expiry.isoformat(),
        provider="internal",
        destination=str(row.workspace_id),
        body={"title": plan.name, "description": output.text},
    )
    if plan.channel:
        config = business.channel(db, row.workspace_id, row.owner_id, plan.channel).data
        if output.action == "notification" and config["provider"] not in (
            "email",
            "slack",
        ):
            raise workspace_service.Conflict()
        action.update(
            channel=str(plan.channel),
            provider=config["provider"],
            destination=config["destination"],
            body=business.proposal(
                config, plan.name, output.text, row.id, args.start, args.reply
            ),
        )
    transition(db, row, "PENDING", action=action, digest=digest(action))


def process(factory, wid, owner, rid):
    lease = str(uuid4())
    with factory() as db, db.begin():
        workspace_service.access(db, owner, wid, workflow=True, lock=True)
        row = owned(db, wid, owner, rid, "run")
        if row.status != "QUEUED" or db.scalar(
            select(Row.id).where(
                Row.workspace_id == wid, Row.kind == "run", Row.status == "RUNNING"
            )
        ):
            return
        plan = studio.Plan.model_validate(row.data["plan"])
        args = Launch.model_validate(row.data["input"])
        row.due = now() + timedelta(seconds=150)
        transition(
            db, row, "RUNNING", lease=lease, attempt=row.data["attempt"] + 1, trace=[]
        )

    def progress(trace):
        with factory() as db, db.begin():
            r = owned(db, wid, owner, rid, "run")
            if r.status != "RUNNING" or r.data["lease"] != lease:
                raise workspace_service.Conflict()
            r.data = {**r.data, "trace": trace}

    try:
        output = studio.run_graph(
            factory,
            ToolScope(owner, wid),
            plan,
            args.instruction,
            get_llm_settings(),
            progress=progress,
        )
        cost = (
            usage_record(
                output.inference, json.loads(os.getenv("WS_MODEL_PRICES") or "{}")
            )
            if output.inference
            else None
        )
        with factory() as db, db.begin():
            workspace_service.access(db, owner, wid, workflow=True, lock=True)
            row = owned(db, wid, owner, rid, "run")
            if row.status != "RUNNING" or row.data["lease"] != lease:
                return
            row.data = {
                **row.data,
                "output": output.model_dump(mode="json"),
                "usage": cost,
            }
            if not fresh(db, row):
                raise workspace_service.Conflict()
            if output.report:
                notify(db, row, "REPORT_READY")
            if output.action:
                draft(db, row, output, plan, args)
            else:
                transition(db, row, "COMPLETED")
    except Exception:
        with factory() as db, db.begin():
            row = owned(db, wid, owner, rid, "run")
            if row.status == "RUNNING" and row.data["lease"] == lease:
                i = len(row.data["trace"])
                transition(
                    db,
                    row,
                    "FAILED",
                    error="CHECK_INPUT_OR_SERVICE",
                    failed_node=plan.nodes[min(i, len(plan.nodes) - 1)].op,
                )


def internal(db, row, actor, action):
    draft = InternalRequestDraft.model_validate(action["body"])
    run = AgentRun(
        workspace_id=row.workspace_id,
        user_id=row.owner_id,
        workflow_type="knowledge_assistant",
        idempotency_key="studio-" + str(row.id),
        status="RUNNING",
        input_payload={
            "instruction": draft.title,
            "operation": "prepare_internal_request",
            "request": action["body"],
        },
        state_payload={
            "agent": AgentState().transition("RUNNING").model_dump(mode="json")
        },
    )
    db.add(run)
    db.flush()
    approval = ir.prepare(db, run, draft, now())
    approval.status = "APPROVED"
    approval.expires_at = row.due
    approval.decided_by = actor
    approval.decided_at = now()
    state = ir.state_of(run).transition("PENDING").transition("RUNNING")
    ir.save_state(run, state)
    checked = ir.validate_preview(run, approval, approval.action_sha256)
    req, state = ir._resume_approved_graph(db, run, approval, checked, now(), state)
    ir.save_state(run, state.transition("COMPLETED"))
    run.output_payload = {
        "tool": "create_internal_request",
        "result": {"request_id": str(req.id), "status": "OPEN"},
    }
    ir.run_audit(db, run, "AGENT_INTERNAL_REQUEST_CREATED", actor)
    return str(req.id)


def decide(factory, wid, actor, rid, choice, expected):
    with factory() as db, db.begin():
        workspace_service.access(db, actor, wid, admin=True, lock=True)
        row = db.scalar(
            select(Row)
            .where(Row.workspace_id == wid, Row.kind == "run", Row.id == rid)
            .with_for_update()
        )
        if not row or row.status != "PENDING":
            raise workspace_service.Conflict()
        action = row.data["action"]
        owner = row.owner_id
        if (
            digest(action) != expected
            or expected != row.data["digest"]
            or action["actor"] != str(owner)
            or action["id"] != str(rid)
            or action["workspace"] != str(wid)
            or datetime.fromisoformat(action["expires"]) != row.due
        ):
            raise workspace_service.Conflict()
        if now() >= row.due:
            transition(db, row, "EXPIRED")
            return "EXPIRED"
        if choice == "reject":
            transition(db, row, "REJECTED", actor)
            return "REJECTED"
        if choice != "approve" or not fresh(db, row):
            raise workspace_service.Conflict()
        workspace_service.access(db, owner, wid, workflow=True)
        transition(db, row, "APPROVED", actor)
        if action["operation"] == "internal":
            ref = internal(db, row, actor, action)
            transition(db, row, "COMPLETED", actor, reference=ref)
            return "COMPLETED"
        ch = business.channel(db, wid, owner, action["channel"])
        if (
            ch.data["destination"] != action["destination"]
            or ch.data["provider"] != action["provider"]
        ):
            raise workspace_service.Conflict()
        secret = business.token(ch)
        row.due = now() + timedelta(seconds=90)
        transition(db, row, "SENDING", actor)
    # Commit the single-use claim BEFORE the network operation.
    try:
        if now() >= datetime.fromisoformat(action["expires"]):
            raise ValueError
        ref = business.deliver(action, secret)
    except Exception:
        ref = None
    with factory() as db, db.begin():
        row = owned(db, wid, owner, rid, "run")
        if row.status == "SENDING":
            transition(
                db, row, "COMPLETED" if ref else "UNCERTAIN", actor, reference=ref
            )
        return row.status
