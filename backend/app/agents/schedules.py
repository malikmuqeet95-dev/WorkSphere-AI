"""Durable, coalescing schedules. Local wall time with one slot per date."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator
from sqlalchemy import select

from app.agents.automation import Launch, Row, enqueue, now, owned, process, transition
from app.agents.contracts import Text
from app.models.entities import AuditLog
from app.schemas.workspace import Input
from app.services import workspace as workspace_service


class Schedule(Input):
    version: UUID
    instruction: Text
    trigger: Literal["daily", "weekly", "ingestion", "event"]
    zone: str = Field(default="UTC", max_length=80)
    hour: int = Field(default=9, ge=0, le=23, strict=True)
    weekday: int = Field(default=0, ge=0, le=6, strict=True)

    @model_validator(mode="after")
    def check(self):
        try:
            ZoneInfo(self.zone)
        except (KeyError, ValueError):
            raise ValueError("Invalid zone") from None
        return self


def next_due(rule, after):
    if rule.trigger in ("event", "ingestion"):
        return after + timedelta(seconds=30)
    location = ZoneInfo(rule.zone)
    day = after.astimezone(location).date()
    for i in range(9):
        t = datetime.combine(
            day + timedelta(days=i), datetime.min.time(), location
        ).replace(hour=rule.hour)
        if t.astimezone(UTC) > after and (
            rule.trigger == "daily" or t.weekday() == rule.weekday
        ):
            return t.astimezone(UTC)
    raise ValueError


def tick(db, row):
    rule = Schedule.model_validate(row.data["rule"])
    wid = row.workspace_id
    stamp = now()
    slot = row.due.isoformat()
    if rule.trigger in ("event", "ingestion"):
        action = (
            "DOCUMENT_INGESTED"
            if rule.trigger == "ingestion"
            else "AGENT_INTERNAL_REQUEST_CREATED"
        )
        event = db.scalar(
            select(AuditLog)
            .where(
                AuditLog.workspace_id == wid,
                AuditLog.action == action,
                AuditLog.created_at > datetime.fromisoformat(row.data["since"]),
                AuditLog.created_at <= stamp,
            )
            .order_by(AuditLog.created_at.desc())
            .limit(1)
        )
        row.data = {**row.data, "since": stamp.isoformat()}
        if not event:
            row.due = next_due(rule, stamp)
            return
        slot = str(event.id)
    enqueue(
        db,
        wid,
        row.owner_id,
        Launch(
            version=rule.version, instruction=rule.instruction, key=uuid5(row.id, slot)
        ),
    )
    row.due = next_due(rule, stamp)


def sweep(factory):
    with factory() as db:
        ids = db.execute(
            select(Row.id, Row.workspace_id, Row.owner_id, Row.kind)
            .where(
                Row.due <= now(),
                Row.kind.in_(["schedule", "run"]),
                Row.status.in_(["ENABLED", "QUEUED", "PENDING", "RUNNING", "SENDING"]),
            )
            .order_by(Row.due)
            .limit(25)
        ).all()
    count = 0
    for rid, wid, owner, kind in ids:
        try:
            with factory() as db, db.begin():
                workspace_service.access(db, owner, wid, workflow=True, lock=True)
                row = owned(db, wid, owner, rid, kind)
                if not row.due or row.due > now():
                    continue
                if kind == "schedule" and row.status == "ENABLED":
                    tick(db, row)
                elif row.status == "RUNNING":
                    transition(db, row, "FAILED", error="LEASE_EXPIRED")
                elif row.status == "PENDING":
                    transition(db, row, "EXPIRED")
                elif row.status == "SENDING":
                    transition(db, row, "UNCERTAIN")
                elif row.status == "QUEUED" and count < 2:
                    row.due = now() + timedelta(seconds=30)
                else:
                    continue
                if row.status != "QUEUED":
                    continue
            process(factory, wid, owner, rid)
            count += 1
        except (
            workspace_service.Conflict,
            workspace_service.NotFound,
            workspace_service.Forbidden,
            workspace_service.Unauthorized,
            ValueError,
        ):
            with factory() as db, db.begin():
                row = owned(db, wid, owner, rid, kind)
                if row.status in {"QUEUED", "ENABLED", "PENDING", "RUNNING", "SENDING"}:
                    transition(
                        db,
                        row,
                        "DISABLED"
                        if kind == "schedule"
                        else "UNCERTAIN"
                        if row.status == "SENDING"
                        else "FAILED",
                        error="SCOPE_UNAVAILABLE",
                    )
