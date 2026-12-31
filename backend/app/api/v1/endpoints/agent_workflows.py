"""Bearer-authenticated, owner-scoped workflow and workspace request endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from redis import Redis

from app.agents import internal_requests, workflows
from app.agents.workflow_contracts import (
    ApprovalDecision,
    ApprovalReceipt,
    RunReceipt,
    WorkflowStart,
)
from app.api.v1.http_security import Actor, AuthConfig, SecureRoute
from app.core.auth_rate_limit import consume, counter_key, get_rate_redis
from app.db.session import get_session_factory
from app.llm.config import LLMSettings, get_llm_settings
from app.schemas.workspace import Pagination

router = APIRouter(
    prefix="/workspaces/{wid}", tags=["agent-workflows"], route_class=SecureRoute
)
requests_router = APIRouter(
    prefix="/workspaces/{wid}", tags=["internal-requests"], route_class=SecureRoute
)
Paging = Annotated[Pagination, Query()]
Cfg = Annotated[LLMSettings, Depends(get_llm_settings)]
Rate = Annotated[Redis, Depends(get_rate_redis)]


@router.post("/agent-runs", status_code=202, response_model=RunReceipt)
def run_workflow(
    wid: UUID,
    data: WorkflowStart,
    actor: Actor,
    settings: Cfg,
    auth: AuthConfig,
    rate: Rate,
):
    consume(rate, counter_key(auth, "agent-start", str(actor)), maximum=10, seconds=60)
    return workflows.start(get_session_factory(), actor, wid, data, settings)


@router.get("/agent-runs")
def list_workflows(wid: UUID, actor: Actor, paging: Paging):
    return workflows.list_runs(get_session_factory(), actor, wid, paging)


@router.get("/agent-runs/{rid}")
def workflow_detail(wid: UUID, rid: UUID, actor: Actor):
    return workflows.detail(get_session_factory(), actor, wid, rid)


@router.post(
    "/agent-runs/{rid}/approvals/{aid}/decision",
    status_code=202,
    response_model=ApprovalReceipt,
)
def decide_approval(
    wid: UUID,
    rid: UUID,
    aid: UUID,
    data: ApprovalDecision,
    actor: Actor,
    auth: AuthConfig,
    rate: Rate,
):
    consume(
        rate, counter_key(auth, "agent-decision", str(actor)), maximum=20, seconds=60
    )
    return internal_requests.decide(get_session_factory(), actor, wid, rid, aid, data)


@requests_router.get("/requests")
def list_requests(wid: UUID, actor: Actor, paging: Paging):
    return workflows.list_requests(get_session_factory(), actor, wid, paging)


@requests_router.get("/requests/{qid}")
def request_detail(wid: UUID, qid: UUID, actor: Actor):
    return workflows.request_detail(get_session_factory(), actor, wid, qid)
