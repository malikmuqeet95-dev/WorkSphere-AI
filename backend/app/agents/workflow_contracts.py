"""Public workflow intent, immutable approval preview, and bounded result contracts."""

import hashlib
import json
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.agents.contracts import (
    ShortText,
    StartWorkflow,
    StrictModel,
    Text,
    WorkflowInput,
)

Operation = Literal[
    "auto",
    "search_knowledge",
    "summarize_document",
    "generate_report",
    "prepare_internal_request",
]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class InternalRequestDraft(StrictModel):
    title: ShortText
    description: Text


class WorkflowIntent(WorkflowInput):
    operation: Operation = "auto"
    document_id: Annotated[UUID, Field(strict=False)] | None = None
    title: ShortText | None = None
    request: InternalRequestDraft | None = None

    @model_validator(mode="after")
    def validate_intent(self):
        if self.operation == "prepare_internal_request":
            if (
                self.request is None
                or self.document_id
                or self.title
                or self.allow_cloud
            ):
                raise ValueError("An internal request requires an explicit local draft")
        elif self.request is not None:
            raise ValueError("Request payload is only valid in protected draft mode")
        if self.operation == "summarize_document" and self.document_id is None:
            raise ValueError("Document is required")
        if self.operation not in ("auto", "summarize_document") and self.document_id:
            raise ValueError("Unexpected document")
        if self.operation not in ("auto", "generate_report") and self.title:
            raise ValueError("Unexpected title")
        return self


class WorkflowStart(StartWorkflow):
    input: WorkflowIntent


class ApprovalAction(StrictModel):
    tool: Literal["create_internal_request"] = "create_internal_request"
    workspace_id: UUID
    run_id: UUID
    owner_id: UUID
    draft: InternalRequestDraft


class ApprovalDecision(StrictModel):
    decision: Literal["APPROVE", "REJECT"]
    action_sha256: Digest


class Plan(StrictModel):
    tool: Literal["search_knowledge", "summarize_document", "generate_report"]


class RunReceipt(StrictModel):
    run_id: UUID
    status: str


class ApprovalReceipt(StrictModel):
    approval_id: UUID
    status: Literal["APPROVED", "REJECTED"]
    run_status: Literal["COMPLETED", "REJECTED"]
    request_id: UUID | None = None


def action_digest(action: ApprovalAction) -> str:
    raw = json.dumps(
        action.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class WorkflowPlanResult(StrictModel):
    tool: Literal["search_knowledge", "summarize_document", "generate_report"]
    arguments: dict = Field(repr=False)
