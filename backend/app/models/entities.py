"""Canonical PostgreSQL ORM models (P04-S03).

Only SQLAlchemy metadata is defined here; importing this module never creates
tables or connects to PostgreSQL. Business transitions belong in services.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin


def state_check(column: str, *values: str) -> CheckConstraint:
    """Constrain the stored string values without PostgreSQL native enums."""
    literals = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({literals})", name=f"{column}_values")


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "email = lower(btrim(email)) AND email <> ''", name="email_normalized"
        ),
        CheckConstraint("btrim(full_name) <> ''", name="full_name_not_empty"),
    )

    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    full_name: Mapped[str] = mapped_column(String(150))
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true")
    )


class Workspace(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "workspaces"
    __table_args__ = (CheckConstraint("btrim(name) <> ''", name="name_not_empty"),)

    name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    creator: Mapped[User] = relationship()


class WorkspaceMember(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "workspace_members"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "user_id", name="uq_workspace_members_workspace_user"
        ),
        state_check("role", "ADMIN", "EDITOR", "VIEWER"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="RESTRICT")
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    legacy_limits: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    role: Mapped[str] = mapped_column(
        String(20), default="VIEWER", server_default="VIEWER"
    )
    workspace: Mapped[Workspace] = relationship()
    user: Mapped[User] = relationship()


class RefreshToken(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "refresh_tokens"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "family_id", "id", name="uq_refresh_tokens_user_family_id"
        ),
        ForeignKeyConstraint(
            ["user_id", "family_id", "rotated_from_id"],
            ["refresh_tokens.user_id", "refresh_tokens.family_id", "refresh_tokens.id"],
            name="fk_refresh_tokens_previous_same_family",
            ondelete="RESTRICT",
        ),
        CheckConstraint("expires_at > created_at", name="expiry_after_creation"),
        CheckConstraint(
            "rotated_from_id IS NULL OR rotated_from_id <> id", name="not_self_rotated"
        ),
        CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= created_at", name="revocation_time"
        ),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    family_id: Mapped[UUID] = mapped_column(Uuid, default=uuid4, index=True)
    rotated_from_id: Mapped[UUID | None] = mapped_column(Uuid, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user: Mapped[User] = relationship()


class Document(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "documents"
    series_id: Mapped[UUID] = mapped_column(
        Uuid, default=uuid4, server_default=text("gen_random_uuid()")
    )
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    is_current: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "series_id", "version", name="uq_document_revision"
        ),
        Index(
            "uq_current_document",
            "workspace_id",
            "series_id",
            unique=True,
            postgresql_where=text("is_current"),
        ),
        UniqueConstraint(
            "workspace_id", "sha256", name="uq_documents_workspace_sha256"
        ),
        UniqueConstraint("workspace_id", "id", name="uq_documents_workspace_id"),
        Index("ix_documents_workspace_status", "workspace_id", "status"),
        state_check("status", "PENDING", "PROCESSING", "READY", "FAILED", "DELETING"),
        CheckConstraint("size_bytes >= 0", name="size_nonnegative"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        CheckConstraint("index_generation >= 1", name="index_generation_positive"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="RESTRICT")
    )
    uploaded_by: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    filename: Mapped[str] = mapped_column(String(255))
    mime_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    storage_key: Mapped[str] = mapped_column(Text, unique=True)
    sha256: Mapped[str] = mapped_column(CHAR(64))
    status: Mapped[str] = mapped_column(
        String(20), default="PENDING", server_default="PENDING"
    )
    index_generation: Mapped[int] = mapped_column(
        Integer, default=1, server_default=text("1")
    )
    workspace: Mapped[Workspace] = relationship()
    uploader: Mapped[User] = relationship()


class DocumentChunk(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            name="fk_document_chunks_scoped_document",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "document_id", "chunk_index", name="uq_document_chunks_document_index"
        ),
        UniqueConstraint("workspace_id", "id", name="uq_document_chunks_workspace_id"),
        Index("ix_document_chunks_workspace_document", "workspace_id", "document_id"),
        CheckConstraint("chunk_index >= 0", name="chunk_index_nonnegative"),
        CheckConstraint("token_count >= 0", name="token_count_nonnegative"),
        CheckConstraint("index_generation >= 1", name="index_generation_positive"),
        CheckConstraint(
            "btrim(embedding_version) <> ''", name="embedding_version_not_empty"
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid)
    document_id: Mapped[UUID] = mapped_column(Uuid)
    chunk_index: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int] = mapped_column(Integer)
    source_locator: Mapped[dict[str, Any]] = mapped_column(JSONB)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    index_generation: Mapped[int] = mapped_column(Integer)
    embedding_version: Mapped[str] = mapped_column(String(100))
    document: Mapped[Document] = relationship(viewonly=True)


class IngestionJob(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "ingestion_jobs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            name="fk_ingestion_jobs_scoped_document",
            ondelete="RESTRICT",
        ),
        Index("ix_ingestion_jobs_workspace_document", "workspace_id", "document_id"),
        Index(
            "uq_ingestion_jobs_active_document",
            "document_id",
            unique=True,
            postgresql_where=text("status IN ('QUEUED', 'RUNNING')"),
        ),
        Index("ix_ingestion_jobs_status_published", "status", "published_at"),
        state_check("status", "QUEUED", "RUNNING", "SUCCEEDED", "FAILED"),
        CheckConstraint("attempt_count >= 0", name="attempt_count_nonnegative"),
        CheckConstraint("index_generation >= 1", name="index_generation_positive"),
        CheckConstraint(
            "(status = 'RUNNING' AND lease_token IS NOT NULL AND "
            "lease_expires_at IS NOT NULL) "
            "OR (status <> 'RUNNING' AND lease_token IS NULL AND "
            "lease_expires_at IS NULL)",
            name="lease_state",
        ),
        CheckConstraint(
            "(status IN ('SUCCEEDED', 'FAILED')) = (finished_at IS NOT NULL)",
            name="finished_state",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid)
    document_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    status: Mapped[str] = mapped_column(
        String(20), default="QUEUED", server_default="QUEUED"
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0")
    )
    error_code: Mapped[str | None] = mapped_column(String(100))
    error_message: Mapped[str | None] = mapped_column(Text)
    index_generation: Mapped[int] = mapped_column(Integer)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[UUID | None] = mapped_column(Uuid)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    document: Mapped[Document] = relationship(viewonly=True)


class Conversation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_conversations_workspace_id"),
        Index(
            "ix_conversations_workspace_user_updated",
            "workspace_id",
            "user_id",
            "updated_at",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="RESTRICT")
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    title: Mapped[str] = mapped_column(
        String(200), default="New conversation", server_default="New conversation"
    )
    workspace: Mapped[Workspace] = relationship()
    owner: Mapped[User] = relationship()


class Message(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            name="fk_messages_scoped_conversation",
            ondelete="CASCADE",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_messages_workspace_id"),
        UniqueConstraint(
            "conversation_id",
            "role",
            "client_request_id",
            name="uq_messages_conversation_role_request",
        ),
        Index("ix_messages_conversation_created", "conversation_id", "created_at"),
        Index("ix_messages_scoped_conversation", "workspace_id", "conversation_id"),
        state_check("role", "USER", "ASSISTANT"),
        state_check("status", "STREAMING", "COMPLETED", "FAILED"),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid)
    conversation_id: Mapped[UUID] = mapped_column(Uuid)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[str] = mapped_column(String(20))
    client_request_id: Mapped[UUID] = mapped_column(Uuid)
    conversation: Mapped[Conversation] = relationship(viewonly=True)


class MessageCitation(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "message_citations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "message_id"],
            ["messages.workspace_id", "messages.id"],
            name="fk_message_citations_scoped_message",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "chunk_id"],
            ["document_chunks.workspace_id", "document_chunks.id"],
            name="fk_message_citations_scoped_chunk",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "message_id", "citation_index", name="uq_message_citations_message_index"
        ),
        Index("ix_message_citations_scoped_message", "workspace_id", "message_id"),
        Index("ix_message_citations_scoped_chunk", "workspace_id", "chunk_id"),
        CheckConstraint("citation_index >= 0", name="citation_index_nonnegative"),
        CheckConstraint(
            "chunk_id IS NOT NULL OR NOT is_valid", name="valid_requires_chunk"
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid)
    message_id: Mapped[UUID] = mapped_column(Uuid)
    chunk_id: Mapped[UUID | None] = mapped_column(Uuid)
    citation_index: Mapped[int] = mapped_column(Integer)
    source_label: Mapped[str] = mapped_column(Text)
    source_locator: Mapped[dict[str, Any]] = mapped_column(JSONB)
    is_valid: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true")
    )
    message: Mapped[Message] = relationship(viewonly=True)
    chunk: Mapped[DocumentChunk | None] = relationship(viewonly=True)


class AgentRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_agent_runs_workspace_id"),
        UniqueConstraint(
            "workspace_id",
            "user_id",
            "idempotency_key",
            name="uq_agent_runs_workspace_user_key",
        ),
        Index("ix_agent_runs_workspace_status", "workspace_id", "status"),
        state_check(
            "status",
            "PENDING",
            "RUNNING",
            "AWAITING_APPROVAL",
            "COMPLETED",
            "REJECTED",
            "FAILED",
        ),
        CheckConstraint(
            "btrim(idempotency_key) <> ''", name="idempotency_key_not_empty"
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="RESTRICT")
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    workflow_type: Mapped[str] = mapped_column(String(50))
    input_payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    state_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    output_payload: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True)
    )
    status: Mapped[str] = mapped_column(
        String(30), default="PENDING", server_default="PENDING"
    )
    idempotency_key: Mapped[str] = mapped_column(String(100))
    workspace: Mapped[Workspace] = relationship()
    owner: Mapped[User] = relationship()


class AgentApproval(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "agent_approvals"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "agent_run_id"],
            ["agent_runs.workspace_id", "agent_runs.id"],
            name="fk_agent_approvals_scoped_run",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_agent_approvals_workspace_id"),
        Index("ix_agent_approvals_scoped_run", "workspace_id", "agent_run_id"),
        Index("ix_agent_approvals_status_expiry", "status", "expires_at"),
        state_check("status", "PENDING", "APPROVED", "REJECTED"),
        CheckConstraint("action_sha256 ~ '^[0-9a-f]{64}$'", name="action_hash_format"),
        CheckConstraint("expires_at > created_at", name="expiry_after_creation"),
        CheckConstraint(
            "(status = 'PENDING' AND decided_at IS NULL AND decided_by IS"
            " NULL AND decision_reason IS NULL) "
            "OR (status = 'APPROVED' AND decided_at IS NOT NULL AND "
            "decided_by IS NOT NULL "
            "AND decided_at < expires_at) "
            "OR (status = 'REJECTED' AND decided_at IS NOT NULL "
            "AND (decided_by IS NOT NULL OR (decision_reason IS NOT NULL "
            "AND decision_reason = 'EXPIRED')))",
            name="decision_state",
        ),
        CheckConstraint(
            "consumed_at IS NULL OR (status = 'APPROVED' AND consumed_at >= decided_at "
            "AND consumed_at < expires_at)",
            name="consumption_state",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(Uuid)
    agent_run_id: Mapped[UUID] = mapped_column(Uuid)
    action_payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    action_sha256: Mapped[str] = mapped_column(CHAR(64))
    status: Mapped[str] = mapped_column(
        String(20), default="PENDING", server_default="PENDING"
    )
    decided_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(String(100))
    agent_run: Mapped[AgentRun] = relationship(viewonly=True)
    decider: Mapped[User | None] = relationship()


class InternalRequest(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "internal_requests"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "agent_approval_id"],
            ["agent_approvals.workspace_id", "agent_approvals.id"],
            name="fk_internal_requests_scoped_approval",
            ondelete="RESTRICT",
        ),
        Index("ix_internal_requests_workspace_created", "workspace_id", "created_at"),
        state_check("status", "OPEN", "CLOSED"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="RESTRICT")
    )
    agent_approval_id: Mapped[UUID] = mapped_column(Uuid, unique=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), default="OPEN", server_default="OPEN"
    )
    workspace: Mapped[Workspace] = relationship()
    approval: Mapped[AgentApproval] = relationship(viewonly=True)


class LLMUsageEvent(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "llm_usage_events"
    __table_args__ = (
        Index("ix_llm_usage_events_workspace_created", "workspace_id", "created_at"),
        CheckConstraint("input_tokens >= 0", name="input_tokens_nonnegative"),
        CheckConstraint("output_tokens >= 0", name="output_tokens_nonnegative"),
        CheckConstraint("latency_ms >= 0", name="latency_nonnegative"),
        CheckConstraint("estimated_cost_usd >= 0", name="cost_nonnegative"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="RESTRICT")
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    provider: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(150))
    operation: Mapped[str] = mapped_column(String(50))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int] = mapped_column(Integer)
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 8))
    trace_id: Mapped[str | None] = mapped_column(Text)
    workspace: Mapped[Workspace] = relationship()
    user: Mapped[User] = relationship()


class AuditLog(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_workspace_created", "workspace_id", "created_at"),
    )

    workspace_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="RESTRICT")
    )
    actor_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    action: Mapped[str] = mapped_column(String(100))
    resource_type: Mapped[str] = mapped_column(String(50))
    resource_id: Mapped[UUID | None] = mapped_column(Uuid)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    workspace: Mapped[Workspace | None] = relationship()
    actor: Mapped[User | None] = relationship()


class Invitation(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "invitations"
    __table_args__ = (state_check("role", "ADMIN", "EDITOR", "VIEWER"),)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    invited_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    email: Mapped[str] = mapped_column(String(320))
    role: Mapped[str] = mapped_column(String(20))
    digest: Mapped[str] = mapped_column(CHAR(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Feedback(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "feedback"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "message_id"],
            ["messages.workspace_id", "messages.id"],
            ondelete="CASCADE",
            name="fk_feedback_message",
        ),
        UniqueConstraint("user_id", "message_id", name="uq_feedback_rating"),
        state_check("rating", "UP", "DOWN"),
        state_check("review", "NEW", "CANDIDATE", "DISMISSED"),
    )
    workspace_id: Mapped[UUID] = mapped_column(Uuid)
    message_id: Mapped[UUID] = mapped_column(Uuid)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    rating: Mapped[str] = mapped_column(String(4))
    category: Mapped[str | None] = mapped_column(String(60))
    correction: Mapped[str | None] = mapped_column(Text)
    review: Mapped[str] = mapped_column(String(16), server_default="NEW")


class Connector(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "connectors"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "provider", "remote_id", name="uq_connector_source"
        ),
    )
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    provider: Mapped[str] = mapped_column(String(12))
    remote_id: Mapped[str] = mapped_column(String(160))
    sealed: Mapped[str] = mapped_column(Text)
    revision: Mapped[str | None] = mapped_column(String(200))
    document_id: Mapped[UUID | None] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(40))
    scheduled: Mapped[bool] = mapped_column(Boolean)
    next_run: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lease: Mapped[UUID | None] = mapped_column(Uuid)
    failures: Mapped[int] = mapped_column(Integer, default=0)


class Automation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "automations"
    __table_args__ = (
        UniqueConstraint("workspace_id", "kind", "key", name="uq_automation_key"),
        Index("ix_automation_due", "kind", "status", "due"),
    )
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"))
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(20))
    key: Mapped[str] = mapped_column(String(180))
    status: Mapped[str] = mapped_column(String(24))
    data: Mapped[dict] = mapped_column(JSONB)
    due: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
