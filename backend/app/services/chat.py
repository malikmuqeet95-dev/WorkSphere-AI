"""Scoped ownership, short transactions, request idempotency and finalization."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.ingestion.embeddings import EMBEDDING_VERSION
from app.llm.prompts import GENERAL, render
from app.llm.types import MAX_INPUT_CHARS, GenerationRequest, Usage
from app.llm.types import Message as PromptMessage
from app.models.entities import (
    AuditLog,
    Conversation,
    Document,
    DocumentChunk,
    LLMUsageEvent,
    Message,
    MessageCitation,
)
from app.schemas.chat import CitationView, ConversationView, MessageView, UsageSummary
from app.schemas.workspace import Page
from app.services import grounded
from app.services import workspace as workspace_service

# Strictly longer than maximum provider wall-clock timeout (300s).
LEASE = timedelta(minutes=10)


def owned(db, actor, wid, cid, *, lock=False):
    workspace_service.access(db, actor, wid, lock=lock)
    query = select(Conversation).where(
        Conversation.id == cid,
        Conversation.workspace_id == wid,
        Conversation.user_id == actor,
    )
    if lock:
        query = query.with_for_update()
    conversation = db.scalar(query)
    if conversation is None:
        raise workspace_service.NotFound("Conversation not found")
    return conversation


def create(db, actor, wid, data):
    with db.begin():
        workspace_service.access(db, actor, wid, lock=True)
        row = Conversation(workspace_id=wid, user_id=actor, title=data.title)
        db.add(row)
        db.flush()
        workspace_service.audit(
            db, actor, wid, "CONVERSATION_CREATED", "conversation", row.id
        )
        return ConversationView.model_validate(row)


def list_all(db, actor, wid, paging):
    with db.begin():
        workspace_service.access(db, actor, wid)
        query = select(Conversation).where(
            Conversation.workspace_id == wid, Conversation.user_id == actor
        )
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        rows = db.scalars(
            query.order_by(Conversation.updated_at.desc(), Conversation.id)
            .offset(paging.offset)
            .limit(paging.limit)
        ).all()
        return workspace_service.result_page(rows, total, paging, ConversationView)


def detail(db, actor, wid, cid):
    with db.begin():
        return ConversationView.model_validate(owned(db, actor, wid, cid))


def rename(db, actor, wid, cid, data):
    with db.begin():
        row = owned(db, actor, wid, cid, lock=True)
        row.title = data.title
        row.updated_at = datetime.now(UTC)
        db.flush()
        workspace_service.audit(
            db, actor, wid, "CONVERSATION_RENAMED", "conversation", cid
        )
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
            raise workspace_service.Conflict("Active generation")
        workspace_service.audit(
            db, actor, wid, "CONVERSATION_DELETED", "conversation", cid
        )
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
        grouped = citation_views(db, wid, ids)
        knowledge = set(
            db.scalars(
                select(AuditLog.resource_id).where(
                    AuditLog.workspace_id == wid,
                    AuditLog.action == "RAG_TURN_RESERVED",
                    AuditLog.resource_type == "message",
                    AuditLog.resource_id.in_(ids),
                )
            )
        )
        return Page[MessageView](
            items=[
                MessageView.model_validate(m).model_copy(
                    update={
                        "citations": grouped.get(m.id, []),
                        "knowledge": m.id in knowledge,
                    }
                )
                for m in rows
            ],
            total=total,
            limit=paging.limit,
            offset=paging.offset,
        )


def citation_views(db, wid, ids):
    if not ids:
        return {}
    rows = db.execute(
        select(MessageCitation, DocumentChunk, Document)
        .outerjoin(
            DocumentChunk,
            and_(
                DocumentChunk.workspace_id == MessageCitation.workspace_id,
                DocumentChunk.id == MessageCitation.chunk_id,
            ),
        )
        .outerjoin(
            Document,
            and_(
                Document.workspace_id == DocumentChunk.workspace_id,
                Document.id == DocumentChunk.document_id,
            ),
        )
        .where(MessageCitation.workspace_id == wid, MessageCitation.message_id.in_(ids))
        .order_by(MessageCitation.citation_index)
    ).all()
    grouped = {}
    for c, chunk, doc in rows:
        valid = bool(
            c.is_valid
            and chunk is not None
            and doc is not None
            and doc.status == "READY"
            and chunk.index_generation == doc.index_generation
            and chunk.embedding_version == EMBEDDING_VERSION
        )
        view = CitationView(
            citation_index=c.citation_index,
            source_label=c.source_label,
            source_locator=c.source_locator,
            is_valid=valid,
            document_id=doc.id if valid else None,
            filename=doc.filename if valid else None,
        )
        grouped.setdefault(c.message_id, []).append(view)
    return grouped


def is_knowledge(db, wid, mid):
    return (
        db.scalar(
            select(AuditLog.id)
            .where(
                AuditLog.workspace_id == wid,
                AuditLog.resource_id == mid,
                AuditLog.resource_type == "message",
                AuditLog.action == "RAG_TURN_RESERVED",
            )
            .limit(1)
        )
        is not None
    )


@dataclass(frozen=True)
class Turn:
    wid: UUID
    cid: UUID
    actor: UUID
    message_id: UUID
    request: GenerationRequest | None
    replay: str | None = None
    mode: str = "general"
    question: str = ""
    replay_citations: tuple[CitationView, ...] = ()
    document_ids: tuple[UUID, ...] = ()
    advanced: bool = False
    previous: str = ""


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
    assistants = [row.id for row in rows if row.role == "ASSISTANT"]
    grounded_ids = (
        set(
            db.scalars(
                select(AuditLog.resource_id).where(
                    AuditLog.workspace_id == wid,
                    AuditLog.resource_type == "message",
                    AuditLog.action == "RAG_TURN_RESERVED",
                    AuditLog.resource_id.in_(assistants),
                )
            ).all()
        )
        if assistants
        else set()
    )
    blocked = {row.client_request_id for row in rows if row.id in grounded_ids}
    pairs = {}
    for row in rows:
        if row.client_request_id not in blocked:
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
        ids = tuple(dict.fromkeys(data.document_ids))
        options = (
            {"documents": [str(x) for x in ids], "advanced": data.advanced}
            if ids or data.advanced
            else {}
        )
        if options and data.mode != "knowledge":
            raise workspace_service.Conflict()
        if existing:
            user, assistant = existing.get("USER"), existing.get("ASSISTANT")
            if (
                user is None
                or assistant is None
                or user.content != data.content
                or assistant.status != "COMPLETED"
                or is_knowledge(db, wid, assistant.id) != (data.mode == "knowledge")
            ):
                raise workspace_service.Conflict(
                    "Request already active, failed or conflicts"
                )
            if data.mode == "knowledge":
                prior = db.scalar(
                    select(AuditLog.metadata_).where(
                        AuditLog.workspace_id == wid,
                        AuditLog.action == "RAG_TURN_RESERVED",
                        AuditLog.resource_id == assistant.id,
                    )
                )
                if (prior or {}) != options:
                    raise workspace_service.Conflict()
            saved = citation_views(db, wid, [assistant.id]).get(assistant.id, [])
            return Turn(
                wid,
                cid,
                actor,
                assistant.id,
                None,
                assistant.content,
                data.mode,
                data.content,
                tuple(saved),
            )
        if not enabled:
            return None
        if active(db, wid, cid):
            raise workspace_service.Conflict("Active generation")
        request = (
            history_prompt(db, wid, cid, data.content)
            if data.mode == "general"
            else None
        )
        previous = ""
        if data.advanced:
            previous = (
                db.scalar(
                    select(Message.content)
                    .where(
                        Message.workspace_id == wid,
                        Message.conversation_id == cid,
                        Message.role == "USER",
                        Message.status == "COMPLETED",
                    )
                    .order_by(Message.created_at.desc())
                    .limit(1)
                )
                or ""
            )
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
        if data.mode == "knowledge":
            workspace_service.audit(
                db,
                actor,
                wid,
                "RAG_TURN_RESERVED",
                "message",
                assistant.id,
                metadata=options,
            )
        return Turn(
            wid,
            cid,
            actor,
            assistant.id,
            request,
            mode=data.mode,
            question=data.content,
            document_ids=ids,
            advanced=data.advanced,
            previous=previous,
        )


def finalize(
    factory,
    turn,
    settings,
    *,
    success,
    content,
    usage: Usage,
    latency_ms,
    evidence=(),
    citations=(),
    provider_called=True,
):
    """Atomic result + one accounting row, fenced by assistant state."""
    with factory() as db, db.begin():
        # Lock workspace then conversation, matching membership and reservation paths.
        # If access was revoked mid-stream, record only a failed result.
        try:
            owned(db, turn.actor, turn.wid, turn.cid, lock=True)
        except (
            workspace_service.NotFound,
            workspace_service.Unauthorized,
            workspace_service.Forbidden,
        ):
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
        if success and turn.mode == "knowledge":
            if not grounded.still_current(db, turn.wid, evidence):
                success = False
            elif citations:
                for label, passage in citations:
                    db.add(
                        MessageCitation(
                            workspace_id=turn.wid,
                            message_id=assistant.id,
                            chunk_id=passage.chunk_id,
                            citation_index=int(label[1:]) - 1,
                            source_label=label,
                            source_locator=passage.source_locator,
                            is_valid=True,
                        )
                    )
        assistant.status = "COMPLETED" if success else "FAILED"
        assistant.content = content if success else ""
        if provider_called:
            db.add(
                LLMUsageEvent(
                    workspace_id=turn.wid,
                    user_id=turn.actor,
                    provider=settings.llm_provider,
                    model=settings.selected_model,
                    operation=(
                        "rag_chat" if turn.mode == "knowledge" else "general_chat"
                    )
                    + ("" if success else "_failed"),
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
        workspace_service.access(db, actor, wid, admin=True)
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
                    LLMUsageEvent.operation.in_(
                        ("general_chat_failed", "rag_chat_failed")
                    )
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
