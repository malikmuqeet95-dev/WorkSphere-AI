from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import select

from app.api.v1.http_security import Actor, Db, SecureRoute
from app.models.entities import Feedback, Message
from app.schemas.workspace import Input
from app.services import chat
from app.services import workspace as workspace_service

router = APIRouter(
    prefix="/workspaces/{wid}", tags=["feedback"], route_class=SecureRoute
)


class Rating(Input):
    rating: Literal["UP", "DOWN"]
    category: (
        Literal[
            "Incorrect answer",
            "Missing information",
            "Irrelevant answer",
            "Incorrect citations",
            "Unsupported claims",
            "Good and useful answer",
        ]
        | None
    ) = None
    correction: str | None = Field(None, max_length=2000)


class Review(Input):
    review: Literal["CANDIDATE", "DISMISSED"]


def view(row):
    return dict(
        id=row.id,
        message_id=row.message_id,
        rating=row.rating,
        category=row.category,
        correction=row.correction,
        review=row.review,
        updated_at=row.updated_at,
    )


@router.post("/messages/{mid}/feedback")
def rate(wid: UUID, mid: UUID, data: Rating, db: Db, actor: Actor):
    with db.begin():
        workspace_service.access(db, actor, wid, lock=True)
        message = db.scalar(
            select(Message).where(
                Message.workspace_id == wid,
                Message.id == mid,
                Message.role == "ASSISTANT",
                Message.status == "COMPLETED",
            )
        )
        if not message or not chat.is_knowledge(db, wid, mid):
            raise workspace_service.NotFound()
        chat.owned(db, actor, wid, message.conversation_id)
        row = db.scalar(
            select(Feedback).where(
                Feedback.workspace_id == wid,
                Feedback.user_id == actor,
                Feedback.message_id == mid,
            )
        )
        if not row:
            row = Feedback(workspace_id=wid, user_id=actor, message_id=mid)
            db.add(row)
        row.rating, row.category, row.correction, row.review = (
            data.rating,
            data.category,
            data.correction,
            "NEW",
        )
        db.flush()
        workspace_service.audit(db, actor, wid, "FEEDBACK_SAVED", "feedback", row.id)
        return view(row)


@router.get("/feedback")
def ratings(wid: UUID, db: Db, actor: Actor, mine: bool = False):
    with db.begin():
        workspace_service.access(db, actor, wid, admin=not mine)
        query = select(Feedback).where(Feedback.workspace_id == wid)
        if mine:
            query = query.where(Feedback.user_id == actor)
        return [
            view(row) for row in db.scalars(query.order_by(Feedback.updated_at.desc()))
        ]


@router.patch("/feedback/{fid}")
def review(wid: UUID, fid: UUID, data: Review, db: Db, actor: Actor):
    with db.begin():
        workspace_service.access(db, actor, wid, admin=True, lock=True)
        row = db.scalar(
            select(Feedback).where(Feedback.workspace_id == wid, Feedback.id == fid)
        )
        if not row:
            raise workspace_service.NotFound()
        row.review = data.review
        workspace_service.audit(
            db, actor, wid, "FEEDBACK_" + data.review, "feedback", row.id
        )
        db.flush()
        return view(row)
