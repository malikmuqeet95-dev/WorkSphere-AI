"""The write boundary: stored, scoped, fingerprinted, single-use approval only."""

import hmac
import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.agents.contracts import APPROVAL_EXPIRY_HOURS, AgentState
from app.agents.workflow_contracts import (
    ApprovalAction,
    ApprovalReceipt,
    InternalRequestDraft,
    action_digest,
)
from app.models.entities import AgentApproval, AgentRun, AuditLog, InternalRequest
from app.services import workspace as workspace_service


def now_utc():
    return datetime.now(UTC)


def state_of(run):
    state = AgentState.model_validate(run.state_payload["agent"])
    if state.status != run.status:
        raise workspace_service.Conflict("Invalid persisted run state")
    return state


def save_state(run, state):
    run.status = state.status
    run.state_payload = {**run.state_payload, "agent": state.model_dump(mode="json")}


def run_audit(db, run, action, actor=None):
    db.add(
        AuditLog(
            workspace_id=run.workspace_id,
            actor_user_id=actor or run.user_id,
            action=action,
            resource_type="agent_run",
            resource_id=run.id,
            metadata_={},
            created_at=now_utc(),
        )
    )


def owned_run(db, actor, wid, rid):
    run = db.scalar(
        select(AgentRun)
        .where(
            AgentRun.workspace_id == wid, AgentRun.id == rid, AgentRun.user_id == actor
        )
        .with_for_update()
    )
    if run is None:
        raise workspace_service.NotFound("Run not found")
    return run


def prepare(db, run, draft: InternalRequestDraft, now):
    """Called in the finalization transaction with workspace/run locked."""
    state = state_of(run)
    if state.status != "RUNNING":
        raise workspace_service.Conflict("Run not active")
    action = ApprovalAction(
        workspace_id=run.workspace_id,
        run_id=run.id,
        owner_id=run.user_id,
        draft=draft,
    )
    approval = AgentApproval(
        workspace_id=run.workspace_id,
        agent_run_id=run.id,
        action_payload=action.model_dump(mode="json"),
        action_sha256=action_digest(action),
        status="PENDING",
        created_at=now,
        expires_at=now + timedelta(hours=APPROVAL_EXPIRY_HOURS),
    )
    db.add(approval)
    save_state(run, state.step(tool=True).transition("AWAITING_APPROVAL"))
    run_audit(db, run, "AGENT_APPROVAL_REQUESTED")
    db.flush()
    return approval


def validate_preview(run, approval, expected_hash):
    try:
        action = ApprovalAction.model_validate_json(json.dumps(approval.action_payload))
        draft = InternalRequestDraft.model_validate(run.input_payload["request"])
        if (
            action.workspace_id != run.workspace_id
            or action.run_id != run.id
            or action.owner_id != run.user_id
            or action.draft != draft
            or approval.workspace_id != run.workspace_id
            or approval.agent_run_id != run.id
            or not hmac.compare_digest(approval.action_sha256, action_digest(action))
            or not hmac.compare_digest(approval.action_sha256, expected_hash)
        ):
            raise ValueError
        return action
    except (ValueError, TypeError, KeyError):
        raise workspace_service.Conflict("Approval preview no longer matches") from None


def expire_pending(db, run, approval, now):
    if approval.status == "PENDING" and now >= approval.expires_at:
        approval.status = "REJECTED"
        approval.decided_at = now
        approval.decision_reason = "EXPIRED"
        save_state(run, state_of(run).transition("REJECTED"))
        run_audit(db, run, "AGENT_APPROVAL_EXPIRED")
        return True
    return False


def _create_internal_request(db, run, approval, action, now):
    """Never registered as a model-callable tool; caller holds row/workspace locks."""
    now = now_utc()
    if (
        run.status != "RUNNING"
        or approval.status != "APPROVED"
        or approval.consumed_at is not None
        or approval.decided_by is None
        or not (
            member := workspace_service.repo.membership(
                db, run.workspace_id, approval.decided_by
            )
        )
        or member.role != "ADMIN"
        or approval.decided_at is None
        or not approval.decided_at <= now < approval.expires_at
    ):
        raise workspace_service.Conflict("Approval not executable")
    checked = validate_preview(run, approval, approval.action_sha256)
    if checked != action:
        raise workspace_service.Conflict("Approval action mismatch")
    request = InternalRequest(
        workspace_id=run.workspace_id,
        agent_approval_id=approval.id,
        title=action.draft.title,
        description=action.draft.description,
        status="OPEN",
    )
    db.add(request)
    approval.consumed_at = now
    db.flush()
    return request


def _resume_approved_graph(db, run, approval, action, now, state):
    """Second graph invocation: no model, network, or checkpoint replay.
    The single mutation is fenced by the transaction and stored approval.
    """
    from typing import TypedDict

    from langgraph.graph import END, START, StateGraph
    from langsmith import tracing_context

    class ResumeState(TypedDict):
        state: AgentState

    def commit_action(data):
        current = data["state"].step(tool=True)
        return {"state": current}

    flow = StateGraph(ResumeState)
    flow.add_node("commit_action", commit_action)
    flow.add_edge(START, "commit_action")
    flow.add_edge("commit_action", END)
    with tracing_context(enabled=False):
        finished = flow.compile().invoke(
            {"state": state}, config={"recursion_limit": 15}
        )
    # Perform the SQL write on the caller thread, not a graph worker.
    request = _create_internal_request(db, run, approval, action, now)
    return request, finished["state"]


def decide(factory, actor, wid, rid, aid, data):
    expired = False
    with factory() as db, db.begin():
        workspace_service.access(db, actor, wid, lock=True)
        member = workspace_service.repo.membership(db, wid, actor)
        if member.role != "ADMIN":
            raise workspace_service.NotFound("Approval unavailable")
        run = db.scalar(
            select(AgentRun)
            .where(AgentRun.workspace_id == wid, AgentRun.id == rid)
            .with_for_update()
        )
        if run is None:
            raise workspace_service.NotFound("Run not found")
        approval = db.scalar(
            select(AgentApproval)
            .where(
                AgentApproval.workspace_id == wid,
                AgentApproval.agent_run_id == rid,
                AgentApproval.id == aid,
            )
            .with_for_update()
        )
        if approval is None:
            raise workspace_service.NotFound("Approval not found")

        def decision_audit(event):
            if actor == run.user_id:
                run_audit(db, run, event)
            else:
                run_audit(db, run, event, actor)

        action = validate_preview(run, approval, data.action_sha256)
        now = now_utc()
        expired = expire_pending(db, run, approval, now)
        if expired or approval.decision_reason == "EXPIRED":
            expired = True
        elif approval.status != "PENDING":
            if approval.decided_by != actor or data.decision != (
                "APPROVE" if approval.status == "APPROVED" else "REJECT"
            ):
                raise workspace_service.Conflict("Conflicting approval decision")
            request = db.scalar(
                select(InternalRequest).where(
                    InternalRequest.workspace_id == wid,
                    InternalRequest.agent_approval_id == aid,
                )
            )
            if approval.status == "APPROVED" and (
                request is None
                or approval.consumed_at is None
                or run.status != "COMPLETED"
            ):
                raise workspace_service.Conflict("Incomplete approval state")
            receipt = ApprovalReceipt(
                approval_id=aid,
                status=approval.status,
                run_status=run.status,
                request_id=request.id if request else None,
            )
        elif run.status != "AWAITING_APPROVAL":
            raise workspace_service.Conflict("Run not awaiting approval")
        else:
            approval.decided_by, approval.decided_at = actor, now
            if data.decision == "REJECT":
                approval.status, approval.decision_reason = "REJECTED", "REJECTED"
                save_state(run, state_of(run).transition("REJECTED"))
                decision_audit("AGENT_APPROVAL_REJECTED")
                receipt = ApprovalReceipt(
                    approval_id=aid,
                    status="REJECTED",
                    run_status="REJECTED",
                )
            else:
                approval.status = "APPROVED"
                # Resume the state machine only after the explicit decision.
                state = state_of(run).transition("PENDING").transition("RUNNING")
                save_state(run, state)
                decision_audit("AGENT_APPROVAL_APPROVED")
                request, resumed = _resume_approved_graph(
                    db, run, approval, action, now, state
                )
                save_state(run, resumed.transition("COMPLETED"))
                run.output_payload = {
                    "tool": "create_internal_request",
                    "result": {"request_id": str(request.id), "status": "OPEN"},
                }
                decision_audit("AGENT_INTERNAL_REQUEST_CREATED")
                decision_audit("AGENT_RUN_COMPLETED")
                receipt = ApprovalReceipt(
                    approval_id=aid,
                    status="APPROVED",
                    run_status="COMPLETED",
                    request_id=request.id,
                )
    if expired:
        # Crucially outside the transaction: the expiry transition is committed.
        raise workspace_service.Conflict("Approval expired")
    return receipt
