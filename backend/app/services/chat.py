"""Scoped ownership, short transactions, request idempotency and finalization."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.llm.prompts import GENERAL, render
from app.llm.types import MAX_INPUT_CHARS, GenerationRequest, Usage
from app.llm.types import Message as PromptMessage
from app.models.entities import Conversation, LLMUsageEvent, Message, MessageCitation
from app.schemas.phase4 import Page
from app.schemas.phase8 import CitationView, ConversationView, MessageView, UsageSummary
from app.services import phase4

# Strictly longer than maximum provider wall-clock timeout (300s).
LEASE = timedelta(minutes=10)


def owned(db, actor, wid, cid, *, lock=False):
    phase4.access(db, actor, wid, lock=lock)
    query = select(Conversation).where(
        Conversation.id == cid,
        Conversation.workspace_id == wid,
        Conversation.user_id == actor,
    )
    if lock:
        query = query.with_for_update()
    conversation = db.scalar(query)
    if conversation is None:
        raise phase4.NotFound("Conversation not found")
    return conversation


def create(db, actor, wid, data):
    with db.begin():
        phase4.access(db, actor, wid, lock=True)
        row = Conversation(workspace_id=wid, user_id=actor, title=data.title)
        db.add(row)
        db.flush()
        phase4.audit(db, actor, wid, "CONVERSATION_CREATED", "conversation", row.id)
        return ConversationView.model_validate(row)


def list_all(db, actor, wid, paging):
    with db.begin():
        phase4.access(db, actor, wid)
        query = select(Conversation).where(
            Conversation.workspace_id == wid, Conversation.user_id == actor
        )
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        rows = db.scalars(
            query.order_by(Conversation.updated_at.desc(), Conversation.id)
            .offset(paging.offset)
            .limit(paging.limit)
        ).all()
        return phase4.result_page(rows, total, paging, ConversationView)


def detail(db, actor, wid, cid):
    with db.begin():
        return ConversationView.model_validate(owned(db, actor, wid, cid))


def rename(db, actor, wid, cid, data):
    with db.begin():
        row = owned(db, actor, wid, cid, lock=True)
        row.title = data.title
        row.updated_at = datetime.now(UTC)
        db.flush()
        phase4.audit(db, actor, wid, "CONVERSATION_RENAMED", "conversation", cid)
        return ConversationView.model_validate(row)


def expire_stale(db, wid, cid):
    stale = db.scalars(
        select(Message).where(
            Message.workspace_id == wid,
            Message.conversation_id == cid,
            Message.status == "STREAMING",
            Message.created_at < datetime.now(UTC) - LEASE,
        )
    ).all()
    for row in stale:
        row.status = "FAILED"
        row.content = ""
    db.flush()


def active(db, wid, cid):
    return (
        db.scalar(
            select(Message.id)
            .where(
                Message.workspace_id == wid,
                Message.conversation_id == cid,
                Message.status == "STREAMING",
            )
            .limit(1)
        )
        is not None
    )


def delete(db, actor, wid, cid):
    with db.begin():
        row = owned(db, actor, wid, cid, lock=True)
        expire_stale(db, wid, cid)
        if active(db, wid, cid):
            raise phase4.Conflict("Active generation")
        phase4.audit(db, actor, wid, "CONVERSATION_DELETED", "conversation", cid)
        db.delete(row)


def messages(db, actor, wid, cid, paging):
    with db.begin():
        owned(db, actor, wid, cid, lock=True)
        expire_stale(db, wid, cid)
        query = select(Message).where(
            Message.workspace_id == wid, Message.conversation_id == cid
        )
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        # PostgreSQL now() is identical for both rows inserted in one transaction.
        rows = db.scalars(
            query.order_by(
                Message.created_at,
                case((Message.role == "USER", 0), else_=1),
                Message.id,
            )
            .offset(paging.offset)
            .limit(paging.limit)
        ).all()
        ids = [m.id for m in rows]
        citations = (
            db.scalars(
                select(MessageCitation)
                .where(
                    MessageCitation.workspace_id == wid,
                    MessageCitation.message_id.in_(ids),
                )
                .order_by(MessageCitation.citation_index)
            ).all()
            if ids
            else []
        )
        grouped = {}
        for citation in citations:
            grouped.setdefault(citation.message_id, []).append(
                CitationView.model_validate(citation)
            )
        return Page[MessageView](
            items=[
                MessageView.model_validate(m).model_copy(
                    update={"citations": grouped.get(m.id, [])}
                )
                for m in rows
            ],
            total=total,
            limit=paging.limit,
            offset=paging.offset,
        )


@dataclass(frozen=True)
class Turn:
    wid: UUID
    cid: UUID
    actor: UUID
    message_id: UUID
    request: GenerationRequest | None
    replay: str | None = None


def history_prompt(db, wid, cid, content):
    # Only complete pairs, never reuse failed or partial answers.
    rows = db.scalars(
        select(Message)
        .where(
            Message.workspace_id == wid,
            Message.conversation_id == cid,
            Message.status == "COMPLETED",
        )
        .order_by(Message.created_at.desc(), Message.id)
        .limit(40)
    ).all()
    pairs = {}
    for row in rows:
        pairs.setdefault(row.client_request_id, {})[row.role] = row.content
    history = []
    budget = MAX_INPUT_CHARS - len(GENERAL.system) - len(content)
    for pair in pairs.values():
        if set(pair) != {"USER", "ASSISTANT"}:
            continue
        size = len(pair["USER"]) + len(pair["ASSISTANT"])
        if size > budget or any(len(s) > MAX_INPUT_CHARS for s in pair.values()):
            break
        history[0:0] = [
            PromptMessage(role="user", content=pair["USER"]),
            PromptMessage(role="assistant", content=pair["ASSISTANT"]),
        ]
        budget -= size
        if len(history) == 10:
            break
    return render("general_chat", content, history=history).request


def reserve(db, actor, wid, cid, data, enabled):
    with db.begin():
        conversation = owned(db, actor, wid, cid, lock=True)
        expire_stale(db, wid, cid)
        existing = {
            row.role: row
            for row in db.scalars(
                select(Message).where(
                    Message.workspace_id == wid,
                    Message.conversation_id == cid,
                    Message.client_request_id == data.client_request_id,
                )
            ).all()
        }
        if existing:
            user, assistant = existing.get("USER"), existing.get("ASSISTANT")
            if (
                user is None
                or assistant is None
                or user.content != data.content
                or assistant.status != "COMPLETED"
            ):
                raise phase4.Conflict("Request already active, failed or conflicts")
            return Turn(wid, cid, actor, assistant.id, None, assistant.content)
        if not enabled:
            return None
        if active(db, wid, cid):
            raise phase4.Conflict("Active generation")
        request = history_prompt(db, wid, cid, data.content)
        user = Message(
            workspace_id=wid,
            conversation_id=cid,
            client_request_id=data.client_request_id,
            role="USER",
            status="COMPLETED",
            content=data.content,
        )
        assistant = Message(
            workspace_id=wid,
            conversation_id=cid,
            client_request_id=data.client_request_id,
            role="ASSISTANT",
            status="STREAMING",
            content="",
        )
        db.add_all([user, assistant])
        conversation.updated_at = datetime.now(UTC)
        db.flush()
        return Turn(wid, cid, actor, assistant.id, request)


def finalize(factory, turn, settings, *, success, content, usage: Usage, latency_ms):
    """Atomic result + one accounting row, fenced by assistant state."""
    with factory() as db, db.begin():
        # Lock workspace then conversation, matching membership and reservation paths.
        # If access was revoked mid-stream, record only a failed result.
        try:
            owned(db, turn.actor, turn.wid, turn.cid, lock=True)
        except (phase4.NotFound, phase4.Unauthorized, phase4.Forbidden):
            success = False
            # No user access required to clean up its own server-reserved row.
            conv = db.scalar(
                select(Conversation)
                .where(
                    Conversation.id == turn.cid,
                    Conversation.workspace_id == turn.wid,
                    Conversation.user_id == turn.actor,
                )
                .with_for_update()
            )
            if conv is None:
                return False
        assistant = db.scalar(
            select(Message)
            .where(
                Message.id == turn.message_id,
                Message.workspace_id == turn.wid,
                Message.conversation_id == turn.cid,
                Message.role == "ASSISTANT",
            )
            .with_for_update()
        )
        if assistant is None or assistant.status != "STREAMING":
            return False
        assistant.status = "COMPLETED" if success else "FAILED"
        assistant.content = content if success else ""
        db.add(
            LLMUsageEvent(
                workspace_id=turn.wid,
                user_id=turn.actor,
                provider=settings.llm_provider,
                model=settings.selected_model,
                operation="general_chat" if success else "general_chat_failed",
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                latency_ms=latency_ms,
                estimated_cost_usd=None,
                trace_id=str(assistant.id),
            )
        )
        return success


def summary(db: Session, actor, wid):
    with db.begin():
        phase4.access(db, actor, wid, admin=True)
        row = db.execute(
            select(
                func.count(LLMUsageEvent.id),
                func.coalesce(func.sum(LLMUsageEvent.input_tokens), 0),
                func.coalesce(func.sum(LLMUsageEvent.output_tokens), 0),
                func.count(LLMUsageEvent.id).filter(
                    LLMUsageEvent.input_tokens.is_(None)
                ),
                func.count(LLMUsageEvent.id).filter(
                    LLMUsageEvent.output_tokens.is_(None)
                ),
                func.count(LLMUsageEvent.id).filter(
                    LLMUsageEvent.operation == "general_chat_failed"
                ),
            ).where(LLMUsageEvent.workspace_id == wid)
        ).one()
        return UsageSummary(
            event_count=row[0],
            input_tokens=row[1],
            output_tokens=row[2],
            unknown_input_events=row[3],
            unknown_output_events=row[4],
            failed_events=row[5],
        )
