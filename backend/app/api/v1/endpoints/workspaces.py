"""Workspace routes; identity is derived solely from verified bearer token."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.api.v1.http_security import Actor, Db, SecureRoute
from app.schemas.workspace import (
    MemberAdd,
    MemberView,
    Page,
    Pagination,
    WorkspaceCreate,
    WorkspaceUpdate,
    WorkspaceView,
)
from app.services import workspace as workspace_service

router = APIRouter(prefix="/workspaces", tags=["workspaces"], route_class=SecureRoute)
Paging = Annotated[Pagination, Query()]


@router.post("", status_code=201, response_model=WorkspaceView)
def create(data: WorkspaceCreate, db: Db, actor: Actor):
    return workspace_service.create_workspace(db, actor, data)


@router.get("", response_model=Page[WorkspaceView])
def list_all(db: Db, actor: Actor, paging: Paging):
    return workspace_service.list_workspaces(db, actor, paging)


@router.get("/{wid}", response_model=WorkspaceView)
def detail(wid: UUID, db: Db, actor: Actor):
    return workspace_service.get_workspace(db, actor, wid)


@router.patch("/{wid}", response_model=WorkspaceView)
def update(wid: UUID, data: WorkspaceUpdate, db: Db, actor: Actor):
    return workspace_service.update_workspace(db, actor, wid, data)


@router.get("/{wid}/members", response_model=Page[MemberView])
def list_members(wid: UUID, db: Db, actor: Actor, paging: Paging):
    return workspace_service.list_members(db, actor, wid, paging)


@router.post("/{wid}/members", status_code=201, response_model=MemberView)
def add_member(wid: UUID, data: MemberAdd, db: Db, actor: Actor):
    return workspace_service.add_member(db, actor, wid, data)


@router.delete("/{wid}/members/{uid}", status_code=204, response_class=Response)
def remove_member(wid: UUID, uid: UUID, db: Db, actor: Actor):
    workspace_service.remove_member(db, actor, wid, uid)
    return Response(status_code=204)
