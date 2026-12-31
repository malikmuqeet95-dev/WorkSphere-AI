"""Conversation and usage API contracts (no secrets or provider raw responses)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, field_validator

from app.schemas.workspace import Input, View

Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class ConversationCreate(Input):
    title: Title = "New conversation"

    @field_validator("title")
    @classmethod
    def title_valid(cls, value):
        if "\x00" in value:
            raise ValueError("Invalid title")
        return value


class ConversationRename(ConversationCreate):
    title: Title


class ConversationView(View):
    id: UUID
    workspace_id: UUID
    user_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class SendMessage(Input):
    content: str = Field(min_length=1, max_length=2000)
    client_request_id: UUID
    document_ids: list[UUID] = Field(default_factory=list, max_length=5)
    advanced: bool = False
    mode: Literal["general", "knowledge"] = "general"

    @field_validator("content")
    @classmethod
    def valid_content(cls, value):
        if not value.strip() or "\x00" in value:
            raise ValueError("Invalid message")
        return value


class CitationView(View):
    citation_index: int
    source_label: str
    source_locator: dict
    is_valid: bool
    document_id: UUID | None = None
    filename: str | None = None


class MessageView(View):
    knowledge: bool = False
    id: UUID
    workspace_id: UUID
    conversation_id: UUID
    role: Literal["USER", "ASSISTANT"]
    content: str
    status: Literal["STREAMING", "COMPLETED", "FAILED"]
    created_at: datetime
    citations: list[CitationView] = Field(default_factory=list)


class UsageSummary(View):
    event_count: int
    input_tokens: int
    output_tokens: int
    unknown_input_events: int
    unknown_output_events: int
    failed_events: int
    estimated_cost_usd: None = None
