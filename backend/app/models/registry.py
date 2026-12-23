"""Import every mapped model before inspecting metadata or running Alembic."""

from app.models.entities import (
    AgentApproval,
    AgentRun,
    AuditLog,
    Conversation,
    Document,
    DocumentChunk,
    IngestionJob,
    InternalRequest,
    LLMUsageEvent,
    Message,
    MessageCitation,
    RefreshToken,
    User,
    Workspace,
    WorkspaceMember,
)

ALL_MODELS = (
    User,
    Workspace,
    WorkspaceMember,
    RefreshToken,
    Document,
    DocumentChunk,
    IngestionJob,
    Conversation,
    Message,
    MessageCitation,
    AgentRun,
    AgentApproval,
    InternalRequest,
    LLMUsageEvent,
    AuditLog,
)
