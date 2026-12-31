"""Durable run journal, owner scoping, bounded graph execution and result views."""

import logging
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, func, select

from app.agents.contracts import (
    ACTIVE_TIMEOUT_SECONDS,
    AgentError,
    AgentState,
    ToolScope,
)
from app.agents.internal_requests import (
    expire_pending,
    now_utc,
    owned_run,
    prepare,
    run_audit,
    save_state,
    state_of,
    validate_preview,
)
from app.agents.workflow_contracts import RunReceipt
from app.agents.workflow_graph import execute_graph
from app.ingestion.embeddings import EMBEDDING_VERSION
from app.llm.errors import LLMError
from app.models.entities import (
    AgentApproval,
    AgentRun,
    AuditLog,
    Document,
    DocumentChunk,
    InternalRequest,
    LLMUsageEvent,
)
from app.services import workspace as workspace_service

logger = logging.getLogger(__name__)
# Grace period for an interrupted worker; replay never starts a second execution.
LEASE_SECONDS = ACTIVE_TIMEOUT_SECONDS + 30


def fail(db, run, code):
    save_state(run, state_of(run).transition("FAILED"))
    run.state_payload = {**run.state_payload, "error_code": code}
    run.output_payload = None
    run_audit(db, run, "AGENT_RUN_FAILED")


def expire_running(db, run, now):
    if run.status == "RUNNING" and now >= datetime.fromisoformat(
        run.state_payload["lease_until"]
    ):
        fail(db, run, "AGENT_TIMEOUT")


def safe_code(exc):
    if isinstance(exc, LLMError):
        return exc.code
    if isinstance(exc, AgentError) and str(exc) in {
        "AGENT_TIMEOUT",
        "AGENT_CLOUD_CONSENT_REQUIRED",
        "AGENT_INVALID_PLAN",
        "AGENT_STALE_EVIDENCE",
        "AGENT_INVALID_ARGUMENTS",
        "AGENT_TOOL_NOT_ALLOWED",
        "AGENT_BUDGET",
    }:
        return str(exc)
    if isinstance(
        exc,
        (
            workspace_service.NotFound,
            workspace_service.Unauthorized,
            workspace_service.Forbidden,
        ),
    ):
        return "AGENT_SCOPE_UNAVAILABLE"
    return "AGENT_EXECUTION_FAILED"


def sources_current(db, wid, output):
    """Suppress persisted knowledge after source deletion/reindex; fail closed."""
    result = output.get("result", {})
    if output.get("tool") == "search_knowledge":
        sources = result.get("items", [])
    elif output.get("tool") in ("generate_report", "summarize_document"):
        sources = result.get("sources", [])
    else:
        return True
    for source in sources:
        row = db.execute(
            select(DocumentChunk, Document.filename)
            .join(
                Document,
                and_(
                    Document.workspace_id == DocumentChunk.workspace_id,
                    Document.id == DocumentChunk.document_id,
                ),
            )
            .where(
                Document.workspace_id == wid,
                Document.status == "READY",
                DocumentChunk.workspace_id == wid,
                DocumentChunk.id == UUID(source["chunk_id"]),
                DocumentChunk.document_id == UUID(source["document_id"]),
                DocumentChunk.embedding_version == EMBEDDING_VERSION,
                DocumentChunk.index_generation == Document.index_generation,
                DocumentChunk.index_generation == source["index_generation"],
            )
        ).first()
        if (
            row is None
            or row[1] != source["filename"]
            or row[0].source_locator != source["source_locator"]
            or ("text" in source and not row[0].content.startswith(source["text"]))
        ):
            return False
    return True


def start(factory, actor, wid, data, settings, *, executor=execute_graph):
    payload = data.input.model_dump(mode="json")
    with factory() as db, db.begin():
        workspace_service.access(db, actor, wid, workflow=True, lock=True)
        run = db.scalar(
            select(AgentRun)
            .where(
                AgentRun.workspace_id == wid,
                AgentRun.user_id == actor,
                AgentRun.idempotency_key == data.idempotency_key,
            )
            .with_for_update()
        )
        if run:
            if run.input_payload != payload or run.workflow_type != data.workflow_type:
                raise workspace_service.Conflict("Idempotency key already used")
            expire_running(db, run, now_utc())
            if run.status == "AWAITING_APPROVAL":
                approval = approval_for(db, run)
                if approval:
                    expire_pending(db, run, approval, now_utc())
            return RunReceipt(run_id=run.id, status=run.status)
        now = now_utc()
        run = AgentRun(
            workspace_id=wid,
            user_id=actor,
            workflow_type=data.workflow_type,
            idempotency_key=data.idempotency_key,
            input_payload=payload,
            status="PENDING",
            state_payload={
                "agent": AgentState().model_dump(mode="json"),
                "lease_until": (now + timedelta(seconds=LEASE_SECONDS)).isoformat(),
            },
        )
        db.add(run)
        db.flush()
        rid = run.id
        run_audit(db, run, "AGENT_RUN_CREATED")
        save_state(run, state_of(run).transition("RUNNING"))
        run_audit(db, run, "AGENT_RUN_STARTED")
    outcome = None
    error = None
    try:
        outcome = executor(
            factory, ToolScope(actor, wid, data.input.allow_cloud), data.input, settings
        )
    except Exception as exc:
        error = safe_code(exc)
        logger.warning("Agent run failed: %s", error)
    # No network/model request is performed while the workspace is locked.
    with factory() as db, db.begin():
        workspace_service.access(db, actor, wid, workflow=True, lock=True)
        run = owned_run(db, actor, wid, rid)
        expire_running(db, run, now_utc())
        if run.status != "RUNNING":
            return RunReceipt(run_id=rid, status=run.status)
        if error:
            fail(db, run, error)
        else:
            state = outcome["state"]
            if state.status != "RUNNING":
                raise workspace_service.Conflict("Invalid graph result")
            save_state(run, state)
            for event in outcome.get("usage", []):
                meta = event["meta"]
                db.add(
                    LLMUsageEvent(
                        workspace_id=wid,
                        user_id=actor,
                        provider=meta["provider"],
                        model=meta["model"],
                        operation=event["operation"],
                        input_tokens=meta["input_tokens"],
                        output_tokens=meta["output_tokens"],
                        latency_ms=meta["latency_ms"],
                        trace_id=meta["request_id"],
                    )
                )
            if outcome.get("draft"):
                if data.input.operation != "prepare_internal_request":
                    raise workspace_service.Conflict("Invalid protected route")
                prepare(db, run, data.input.request, now_utc())
            else:
                output = outcome["result"]
                if not sources_current(db, wid, output):
                    fail(db, run, "AGENT_STALE_EVIDENCE")
                else:
                    run.output_payload = output
                    save_state(run, state.transition("COMPLETED"))
                    run_audit(db, run, "AGENT_RUN_COMPLETED")
        return RunReceipt(run_id=rid, status=run.status)


def approval_for(db, run):
    return db.scalar(
        select(AgentApproval)
        .where(
            AgentApproval.workspace_id == run.workspace_id,
            AgentApproval.agent_run_id == run.id,
        )
        .with_for_update()
    )


def summary(run):
    state = state_of(run)
    return {
        "id": run.id,
        "workspace_id": run.workspace_id,
        "user_id": run.user_id,
        "status": run.status,
        "workflow_type": run.workflow_type,
        "operation": run.input_payload.get("operation", "auto"),
        "created_at": run.created_at,
        "updated_at": run.updated_at,
        "tool_calls": state.tool_calls,
        "graph_steps": state.graph_steps,
        "error_code": run.state_payload.get("error_code"),
    }


def detail(factory, actor, wid, rid):
    with factory() as db, db.begin():
        workspace_service.access(db, actor, wid, lock=True)
        run = owned_run(db, actor, wid, rid)
        expire_running(db, run, now_utc())
        approval = approval_for(db, run)
        preview = None
        if approval is not None:
            expire_pending(db, run, approval, now_utc())
            action = validate_preview(run, approval, approval.action_sha256)
            preview = {
                "id": approval.id,
                "status": approval.status,
                "expires_at": approval.expires_at,
                "action_sha256": approval.action_sha256,
                "action": action.model_dump(mode="json"),
                "decision_reason": approval.decision_reason,
                "consumed_at": approval.consumed_at,
            }
        db.flush()
        events = db.scalars(
            select(AuditLog)
            .where(
                AuditLog.workspace_id == wid,
                AuditLog.resource_type == "agent_run",
                AuditLog.resource_id == rid,
            )
            .order_by(AuditLog.created_at, AuditLog.id)
        ).all()
        output = run.output_payload
        stale = output is not None and not sources_current(db, wid, output)
        return {
            **summary(run),
            "input": run.input_payload,
            "output": None if stale else output,
            "sources_stale": stale,
            "approval": preview,
            "audit": [{"action": e.action, "created_at": e.created_at} for e in events],
        }


def list_runs(factory, actor, wid, paging):
    with factory() as db, db.begin():
        workspace_service.access(db, actor, wid, lock=True)
        filters = (AgentRun.workspace_id == wid, AgentRun.user_id == actor)
        total = db.scalar(select(func.count()).select_from(AgentRun).where(*filters))
        rows = db.scalars(
            select(AgentRun)
            .where(*filters)
            .order_by(AgentRun.created_at.desc(), AgentRun.id.desc())
            .offset(paging.offset)
            .limit(paging.limit)
        ).all()
        for run in rows:
            expire_running(db, run, now_utc())
            if run.status == "AWAITING_APPROVAL":
                approval = approval_for(db, run)
                if approval:
                    expire_pending(db, run, approval, now_utc())
        return {
            "items": [summary(r) for r in rows],
            "total": total,
            "offset": paging.offset,
            "limit": paging.limit,
        }


def request_view(row):
    return {
        "id": row.id,
        "workspace_id": row.workspace_id,
        "title": row.title,
        "description": row.description,
        "status": row.status,
        "created_at": row.created_at,
    }


def list_requests(factory, actor, wid, paging):
    with factory() as db, db.begin():
        workspace_service.access(db, actor, wid)
        filters = (InternalRequest.workspace_id == wid,)
        total = db.scalar(
            select(func.count()).select_from(InternalRequest).where(*filters)
        )
        rows = db.scalars(
            select(InternalRequest)
            .where(*filters)
            .order_by(InternalRequest.created_at.desc(), InternalRequest.id.desc())
            .offset(paging.offset)
            .limit(paging.limit)
        ).all()
        return {
            "items": [request_view(r) for r in rows],
            "total": total,
            "offset": paging.offset,
            "limit": paging.limit,
        }


def request_detail(factory, actor, wid, qid):
    with factory() as db, db.begin():
        workspace_service.access(db, actor, wid)
        row = db.scalar(
            select(InternalRequest).where(
                InternalRequest.workspace_id == wid,
                InternalRequest.id == qid,
            )
        )
        if row is None:
            raise workspace_service.NotFound("Request not found")
        return request_view(row)
