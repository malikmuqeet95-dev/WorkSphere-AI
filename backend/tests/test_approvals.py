"""Strict protected action contracts, fingerprint and state fences."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.agents.contracts import AgentState
from app.agents.internal_requests import (
    _create_internal_request,
    expire_pending,
    validate_preview,
)
from app.agents.registry import PROTECTED_TOOLS, get_tool
from app.agents.workflow_contracts import (
    ApprovalAction,
    ApprovalDecision,
    InternalRequestDraft,
    WorkflowStart,
    action_digest,
)
from app.services import workspace as workspace_service


def preview():
    draft = InternalRequestDraft(
        title="Synthetic request", description="Review team lunch policy."
    )
    action = ApprovalAction(
        workspace_id=uuid4(), run_id=uuid4(), owner_id=uuid4(), draft=draft
    )
    run = SimpleNamespace(
        id=action.run_id,
        workspace_id=action.workspace_id,
        user_id=action.owner_id,
        status="AWAITING_APPROVAL",
        input_payload={"request": draft.model_dump(mode="json")},
        state_payload={"agent": AgentState(status="AWAITING_APPROVAL").model_dump()},
    )
    approval = SimpleNamespace(
        workspace_id=run.workspace_id,
        agent_run_id=run.id,
        action_payload=action.model_dump(mode="json"),
        action_sha256=action_digest(action),
        status="PENDING",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        consumed_at=None,
        decided_by=None,
        decided_at=None,
        decision_reason=None,
    )
    return action, run, approval


def test_hash_is_stable_bound_to_scope_and_text():
    action, _, _ = preview()
    assert len(action_digest(action)) == 64
    assert action_digest(
        ApprovalAction.model_validate_json(action.model_dump_json())
    ) == action_digest(action)
    for change in (
        {"workspace_id": uuid4()},
        {"run_id": uuid4()},
        {"owner_id": uuid4()},
        {"draft": InternalRequestDraft(title="Changed", description="Review policy")},
    ):
        assert action_digest(action.model_copy(update=change)) != action_digest(action)


def test_preview_matches_original():
    action, run, approval = preview()
    assert validate_preview(run, approval, approval.action_sha256) == action


@pytest.mark.parametrize(
    "tamper", ["title", "owner", "run", "workspace", "hash", "input"]
)
def test_preview_tampering_rejected(tamper):
    _, run, approval = preview()
    expected = approval.action_sha256
    if tamper == "title":
        approval.action_payload["draft"]["title"] = "Changed"
    elif tamper in ("owner", "run", "workspace"):
        approval.action_payload[tamper + "_id"] = str(uuid4())
    elif tamper == "hash":
        expected = "0" * 64
    else:
        run.input_payload["request"]["description"] = "Changed"
    with pytest.raises(workspace_service.Conflict):
        validate_preview(run, approval, expected)


@pytest.mark.parametrize(
    "data",
    [
        {"decision": "APPROVE"},
        {"decision": "APPROVE", "action_sha256": "x" * 64},
        {"decision": "APPROVE", "action_sha256": "a" * 64, "title": "Override"},
        {"decision": "approve", "action_sha256": "a" * 64},
        {"decision": "REJECT", "action_sha256": "a" * 64, "actor_id": "foreign"},
    ],
)
def test_decision_requires_hash_no_client_authority(data):
    with pytest.raises(ValidationError):
        ApprovalDecision.model_validate(data)


@pytest.mark.parametrize(
    "data",
    [
        {"operation": "create_internal_request"},
        {"operation": "prepare_internal_request"},
        {
            "operation": "prepare_internal_request",
            "request": {"title": " ", "description": "a"},
        },
        {
            "operation": "prepare_internal_request",
            "request": {"title": "a", "description": "b"},
            "allow_cloud": True,
        },
        {
            "operation": "search_knowledge",
            "request": {"title": "a", "description": "b"},
        },
        {"operation": "summarize_document"},
        {"operation": "search_knowledge", "workspace_id": str(uuid4())},
    ],
)
def test_unsafe_workflow_intents_rejected(data):
    with pytest.raises(ValidationError):
        WorkflowStart.model_validate(
            {"input": {"instruction": "Test", **data}, "idempotency_key": "one"}
        )


def test_write_is_not_dispatchable():
    from app.agents.contracts import AgentError

    for name in PROTECTED_TOOLS:
        with pytest.raises(AgentError):
            get_tool(name)


def test_pending_action_never_executes():
    action, run, approval = preview()
    with pytest.raises(workspace_service.Conflict):
        _create_internal_request(None, run, approval, action, datetime.now(UTC))


def test_expiry_rejects_and_audits():
    _, run, approval = preview()
    db = SimpleNamespace(add=lambda row: None)
    assert expire_pending(db, run, approval, approval.expires_at)
    assert run.status == approval.status == "REJECTED"
    assert approval.decision_reason == "EXPIRED" and approval.consumed_at is None
    assert not expire_pending(db, run, approval, approval.expires_at)
