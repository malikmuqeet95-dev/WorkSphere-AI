"""Approval lifecycle, idempotency, rollback and isolation in real PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import sessionmaker
from test_api_postgres import (
    add_member,
    client,
    engine,
    pytestmark,
    register_login,
    workspace,
)

from app.agents import internal_requests, workflows
from app.agents.workflow_contracts import ApprovalDecision, WorkflowStart
from app.llm.config import LLMSettings
from app.models.entities import AgentApproval, InternalRequest
from app.schemas.workspace import Pagination
from app.services import workspace as workspace_service

assert client and engine and pytestmark

SETTINGS = LLMSettings(_env_file=None)
DRAFT = {
    "title": "Synthetic lunch request",
    "description": "Review the Friday lunch arrangements.",
}


@pytest.fixture
def context(client, engine, monkeypatch):
    owner, auth = register_login(client, "WorkflowOwner")
    member, member_auth = register_login(client, "WorkflowMember")
    outsider, outsider_auth = register_login(client, "WorkflowOutsider")
    wid = workspace(client, auth)
    foreign = workspace(client, outsider_auth)
    add_member(client, auth, wid, member)
    factory = sessionmaker(engine, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(
        "app.api.v1.endpoints.agent_workflows.get_session_factory", lambda: factory
    )
    return (
        factory,
        UUID(owner["id"]),
        UUID(wid),
        UUID(member["id"]),
        UUID(outsider["id"]),
        UUID(foreign),
        auth,
        member_auth,
        outsider_auth,
    )


def start(context, key=None):
    factory, owner, wid, *_ = context
    data = WorkflowStart.model_validate(
        {
            "input": {
                "instruction": "Draft",
                "operation": "prepare_internal_request",
                "request": DRAFT,
            },
            "idempotency_key": key or str(uuid4()),
        }
    )
    receipt = workflows.start(factory, owner, wid, data, SETTINGS)
    assert receipt.status == "AWAITING_APPROVAL"
    return receipt, data, workflows.detail(factory, owner, wid, receipt.run_id)


def decision(detail, choice="APPROVE"):
    return ApprovalDecision(
        decision=choice, action_sha256=detail["approval"]["action_sha256"]
    )


def apply(context, detail, choice="APPROVE", actor=None):
    factory, owner, wid, *_ = context
    return internal_requests.decide(
        factory,
        actor or owner,
        wid,
        detail["id"],
        detail["approval"]["id"],
        decision(detail, choice),
    )


def count(context):
    factory, _, wid, *_ = context
    with factory() as db:
        return db.scalar(
            select(func.count())
            .select_from(InternalRequest)
            .where(InternalRequest.workspace_id == wid)
        )


def test_draft_no_request_then_approve(context):
    _, _, detail = start(context)
    assert count(context) == 0
    assert detail["approval"]["action"]["draft"] == DRAFT
    receipt = apply(context, detail)
    assert receipt.run_status == "COMPLETED" and receipt.request_id
    assert count(context) == 1
    factory, owner, wid, *_ = context
    restored = workflows.detail(factory, owner, wid, detail["id"])
    assert restored["approval"]["consumed_at"] and restored["status"] == "COMPLETED"
    assert restored["tool_calls"] == 2
    assert "AGENT_INTERNAL_REQUEST_CREATED" in [e["action"] for e in restored["audit"]]


def test_reject_creates_nothing(context):
    _, _, detail = start(context)
    assert apply(context, detail, "REJECT").status == "REJECTED"
    assert count(context) == 0
    with pytest.raises(workspace_service.Conflict):
        apply(context, detail)


def test_duplicate_start_and_approve(context):
    receipt, data, detail = start(context)
    factory, owner, wid, *_ = context
    assert workflows.start(factory, owner, wid, data, SETTINGS) == receipt
    a = apply(context, detail)
    b = apply(context, detail)
    assert a == b and count(context) == 1


def test_conflicting_start_key(context):
    _, data, _ = start(context)
    factory, owner, wid, *_ = context
    changed = data.model_copy(
        update={"input": data.input.model_copy(update={"instruction": "Changed"})}
    )
    with pytest.raises(workspace_service.Conflict):
        workflows.start(factory, owner, wid, changed, SETTINGS)


def test_foreign_members_and_workspaces(context):
    _, _, detail = start(context)
    factory, owner, wid, member, outsider, foreign, *_ = context
    for actor in (member, outsider):
        with pytest.raises(workspace_service.NotFound):
            workflows.detail(factory, actor, wid, detail["id"])
        with pytest.raises(workspace_service.NotFound):
            apply(context, detail, actor=actor)
    with pytest.raises(workspace_service.NotFound):
        workflows.detail(factory, owner, foreign, detail["id"])
    assert count(context) == 0


def test_expiration_committed(context):
    _, _, detail = start(context)
    factory, owner, wid, *_ = context
    with factory() as db, db.begin():
        now = datetime.now(UTC)
        db.execute(
            update(AgentApproval)
            .where(AgentApproval.id == detail["approval"]["id"])
            .values(
                created_at=now - timedelta(hours=25),
                expires_at=now - timedelta(hours=1),
            )
        )
    with pytest.raises(workspace_service.Conflict):
        apply(context, detail)
    restored = workflows.detail(factory, owner, wid, detail["id"])
    assert (
        restored["status"] == "REJECTED"
        and restored["approval"]["decision_reason"] == "EXPIRED"
    )
    assert count(context) == 0


def test_tampered_stored_action(context):
    _, _, detail = start(context)
    factory, _, _, *_ = context
    with factory() as db, db.begin():
        action = dict(detail["approval"]["action"])
        action["draft"] = {"title": "Forged", "description": "Forged"}
        db.execute(
            update(AgentApproval)
            .where(AgentApproval.id == detail["approval"]["id"])
            .values(action_payload=action)
        )
    with pytest.raises(workspace_service.Conflict):
        apply(context, detail)
    assert count(context) == 0


def test_rollback_after_action(context, monkeypatch):
    _, _, detail = start(context)
    original = internal_requests.run_audit

    def audit(db, run, event):
        if event == "AGENT_INTERNAL_REQUEST_CREATED":
            raise RuntimeError("simulated transaction failure")
        original(db, run, event)

    monkeypatch.setattr(internal_requests, "run_audit", audit)
    with pytest.raises(RuntimeError):
        apply(context, detail)
    factory, owner, wid, *_ = context
    restored = workflows.detail(factory, owner, wid, detail["id"])
    assert restored["status"] == "AWAITING_APPROVAL" and count(context) == 0


def test_concurrent_approval_is_single_use(context):
    _, _, detail = start(context)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = list(pool.map(lambda _: apply(context, detail), range(2)))
    assert a == b and count(context) == 1


def test_request_visibility_and_list_scope(context):
    _, _, detail = start(context)
    receipt = apply(context, detail)
    factory, _, wid, member, outsider, *_ = context
    assert (
        workflows.request_detail(factory, member, wid, receipt.request_id)["title"]
        == DRAFT["title"]
    )
    assert workflows.list_requests(factory, member, wid, Pagination()).get("total") == 1
    assert workflows.list_runs(factory, member, wid, Pagination()).get("total") == 0
    with pytest.raises(workspace_service.NotFound):
        workflows.list_requests(factory, outsider, wid, Pagination())


def test_http_workflow_and_protected_decision(context, client):
    _, _, wid, _, _, _, auth, member_auth, _ = context
    base = f"/api/v1/workspaces/{wid}"
    run_data = {
        "input": {
            "instruction": "Draft",
            "operation": "prepare_internal_request",
            "request": DRAFT,
        },
        "idempotency_key": str(uuid4()),
    }
    assert client.post(base + "/agent-runs", json=run_data).status_code == 401
    r = client.post(base + "/agent-runs", json=run_data, headers=auth)
    assert r.status_code == 202 and r.json()["status"] == "AWAITING_APPROVAL", r.text
    path = base + "/agent-runs/" + r.json()["run_id"]
    assert client.get(path, headers=member_auth).status_code == 404
    preview = client.get(path, headers=auth).json()["approval"]
    action_path = path + "/approvals/" + preview["id"] + "/decision"
    data = {"decision": "APPROVE", "action_sha256": preview["action_sha256"]}
    assert client.post(action_path, json=data, headers=member_auth).status_code == 404
    assert (
        client.post(
            action_path, json={**data, "title": "Forged"}, headers=auth
        ).status_code
        == 422
    )
    assert client.post(action_path, json=data, headers=auth).status_code == 202
    assert client.get(base + "/requests", headers=member_auth).json()["total"] == 1
    assert count(context) == 1


def test_failed_workflow_persists_safe_error(context):
    from app.llm.errors import LLMError

    factory, owner, wid, *_ = context
    data = WorkflowStart.model_validate(
        {
            "input": {"instruction": "Test", "operation": "search_knowledge"},
            "idempotency_key": str(uuid4()),
        }
    )

    def failing(*args):
        raise LLMError("LLM_AUTH")

    receipt = workflows.start(factory, owner, wid, data, SETTINGS, executor=failing)
    assert receipt.status == "FAILED"
    detail = workflows.detail(factory, owner, wid, receipt.run_id)
    assert detail["error_code"] == "LLM_AUTH" and detail["output"] is None
    assert (
        workflows.start(
            factory,
            owner,
            wid,
            data,
            SETTINGS,
            executor=lambda *a: pytest.fail("replayed"),
        )
        == receipt
    )


def test_usage_and_read_result_persist_once(context):
    from app.agents.contracts import AgentState
    from app.models.entities import LLMUsageEvent

    factory, owner, wid, *_ = context
    data = WorkflowStart.model_validate(
        {
            "input": {"instruction": "Test", "operation": "auto"},
            "idempotency_key": str(uuid4()),
        }
    )
    trace = str(uuid4())

    def read(*args):
        return {
            "state": AgentState(status="RUNNING", tool_calls=1, graph_steps=3),
            "result": {
                "tool": "search_knowledge",
                "result": {"items": [], "mode": "hybrid"},
            },
            "usage": [
                {
                    "operation": "agent_plan",
                    "meta": {
                        "request_id": trace,
                        "provider": "ollama",
                        "model": "test",
                        "input_tokens": 23,
                        "output_tokens": 3,
                        "latency_ms": 5,
                    },
                }
            ],
        }

    receipt = workflows.start(factory, owner, wid, data, SETTINGS, executor=read)
    assert receipt.status == "COMPLETED"
    assert (
        workflows.start(
            factory,
            owner,
            wid,
            data,
            SETTINGS,
            executor=lambda *a: pytest.fail("replayed"),
        )
        == receipt
    )
    assert (
        workflows.detail(factory, owner, wid, receipt.run_id)["output"]["tool"]
        == "search_knowledge"
    )
    with factory() as db:
        events = db.scalars(
            select(LLMUsageEvent).where(LLMUsageEvent.trace_id == trace)
        ).all()
        assert (
            len(events) == 1
            and events[0].input_tokens == 23
            and events[0].workspace_id == wid
        )


def test_stale_running_lease_fenced(context):
    from app.agents.contracts import AgentState
    from app.models.entities import AgentRun

    factory, owner, wid, *_ = context
    data = WorkflowStart.model_validate(
        {
            "input": {"instruction": "Test", "operation": "search_knowledge"},
            "idempotency_key": str(uuid4()),
        }
    )
    with factory() as db, db.begin():
        run = AgentRun(
            workspace_id=wid,
            user_id=owner,
            workflow_type=data.workflow_type,
            idempotency_key=data.idempotency_key,
            input_payload=data.input.model_dump(mode="json"),
            state_payload={
                "agent": AgentState(status="RUNNING").model_dump(mode="json"),
                "lease_until": (datetime.now(UTC) - timedelta(seconds=1)).isoformat(),
            },
            status="RUNNING",
        )
        db.add(run)
        db.flush()
        rid = run.id
    receipt = workflows.start(
        factory, owner, wid, data, SETTINGS, executor=lambda *a: pytest.fail("replayed")
    )
    assert receipt.run_id == rid and receipt.status == "FAILED"
    assert workflows.detail(factory, owner, wid, rid)["error_code"] == "AGENT_TIMEOUT"


def test_editor_request_admin_decision(context):
    from app.repositories.workspace import membership

    factory, admin, wid, editor, *_ = context
    with factory() as db, db.begin():
        membership(db, wid, editor).role = "EDITOR"
    receipt, _, detail = start((factory, editor, wid))
    with pytest.raises(workspace_service.NotFound):
        apply(context, detail, actor=editor)
    result = apply(context, detail, actor=admin)
    assert result.status == "APPROVED"
    assert (
        workflows.detail(factory, editor, wid, receipt.run_id)["status"] == "COMPLETED"
    )
