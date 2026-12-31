"""Team access. Only the creation response contains the token."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import select

from app.api.v1.endpoints.product import rows
from app.api.v1.http_security import Actor, Db, SecureRoute
from app.models.entities import Invitation, User, WorkspaceMember
from app.repositories import workspace as repo
from app.schemas.workspace import Input
from app.services import workspace as svc

router = APIRouter(tags=["team"], route_class=SecureRoute)


class Change(Input):
    role: Literal["ADMIN", "EDITOR", "VIEWER"]


class Invite(Change):
    email: str = Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Accept(Input):
    token: str = Field(pattern="^[a-zA-Z0-9_-]{43}$")


@router.get("/workspaces/{wid}/team")
def team(wid: UUID, actor: Actor, db: Db):
    with db.begin():
        svc.access(db, actor, wid)
        admin = repo.membership(db, wid, actor).role == "ADMIN"
        args = {"wid": wid, "admin": admin}
        return dict(
            admin=admin,
            members=rows(
                db,
                """SELECT u.id,u.full_name,
        CASE WHEN :admin THEN u.email END email,m.role,m.legacy_limits
        FROM workspace_members m JOIN users u ON u.id=m.user_id
        WHERE m.workspace_id=:wid ORDER BY u.full_name""",
                args,
            ),
            pending=rows(
                db,
                """SELECT id,email,role,expires_at FROM invitations
        WHERE workspace_id=:wid AND closed_at IS NULL AND expires_at>now()""",
                args,
            )
            if admin
            else [],
        )


@router.patch("/workspaces/{wid}/members/{uid}")
def change(wid: UUID, uid: UUID, data: Change, actor: Actor, db: Db):
    with db.begin():
        svc.access(db, actor, wid, admin=True, lock=True)
        m = repo.membership(db, wid, uid)
        if not m:
            raise svc.NotFound()
        if (
            m.role == "ADMIN"
            and data.role != "ADMIN"
            and repo.active_user(db, uid)
            and repo.active_admin_count(db, wid) <= 1
        ):
            raise svc.Conflict()
        m.role = data.role
        m.legacy_limits = False
        svc.audit(db, actor, wid, "ROLE_CHANGED_" + data.role, "workspace_member", m.id)
        return data


@router.post("/workspaces/{wid}/invitations", status_code=201)
def invite(wid: UUID, data: Invite, actor: Actor, db: Db):
    with db.begin():
        svc.access(db, actor, wid, admin=True, lock=True)
        email = data.email.lower()
        uid = db.scalar(select(User.id).where(User.email == email))
        now = datetime.now(UTC)
        if (uid and repo.membership(db, wid, uid)) or db.scalar(
            select(Invitation.id).where(
                Invitation.workspace_id == wid,
                Invitation.email == email,
                Invitation.closed_at.is_(None),
                Invitation.expires_at > now,
            )
        ):
            raise svc.Conflict()
        token = token_urlsafe(32)
        row = Invitation(
            workspace_id=wid,
            email=email,
            role=data.role,
            invited_by=actor,
            digest=sha256(token.encode()).hexdigest(),
            expires_at=now + timedelta(days=3),
        )
        db.add(row)
        db.flush()
        svc.audit(db, actor, wid, "INVITATION_CREATED", "invitation", row.id)
        return {"token": token, "expires_at": row.expires_at, "delivered": False}


@router.delete("/workspaces/{wid}/invitations/{iid}")
def cancel(wid: UUID, iid: UUID, actor: Actor, db: Db):
    with db.begin():
        svc.access(db, actor, wid, admin=True, lock=True)
        row = db.scalar(
            select(Invitation).where(
                Invitation.id == iid,
                Invitation.workspace_id == wid,
                Invitation.closed_at.is_(None),
            )
        )
        if not row:
            raise svc.NotFound()
        row.closed_at = datetime.now(UTC)
        svc.audit(db, actor, wid, "INVITATION_REVOKED", "invitation", iid)
        return {"revoked": True}


@router.post("/invitations/accept")
def accept(data: Accept, actor: Actor, db: Db):
    with db.begin():
        user = svc.actor(db, actor)
        filters = (
            Invitation.email == user.email,
            Invitation.digest == sha256(data.token.encode()).hexdigest(),
        )
        wid = db.scalar(select(Invitation.workspace_id).where(*filters))
        if not wid or not repo.workspace(db, wid, lock=True):
            raise svc.NotFound()
        row = db.scalar(
            select(Invitation)
            .where(*filters, Invitation.workspace_id == wid)
            .with_for_update()
        )
        now = datetime.now(UTC)
        if not row or row.closed_at or row.expires_at <= now:
            raise svc.NotFound()
        svc.access(db, row.invited_by, wid, admin=True)
        if repo.membership(db, wid, actor):
            raise svc.Conflict()
        row.closed_at = now
        db.add(WorkspaceMember(workspace_id=wid, user_id=actor, role=row.role))
        svc.audit(db, actor, wid, "INVITATION_ACCEPTED", "invitation", row.id)
        return {"workspace_id": wid}


@router.get("/workspaces/{wid}/approvals")
def approvals(wid: UUID, actor: Actor, db: Db):
    with db.begin():
        svc.access(db, actor, wid)
        return rows(
            db,
            """SELECT a.id,a.agent_run_id,a.expires_at,a.action_sha256,
        a.action_payload->'draft' draft,m.role='ADMIN' AS can_decide
        FROM agent_approvals a JOIN agent_runs r ON a.agent_run_id=r.id
        JOIN workspace_members m ON m.workspace_id=a.workspace_id
        WHERE a.workspace_id=:wid AND a.status='PENDING' AND a.expires_at>now()
        AND m.user_id=:uid AND (r.user_id=:uid OR m.role='ADMIN')
        ORDER BY a.expires_at""",
            dict(wid=wid, uid=actor),
        )
