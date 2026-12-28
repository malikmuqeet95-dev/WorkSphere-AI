"""Strict internal and future workflow contracts; no model-supplied authority."""

from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)

from app.llm.structured import Label

MAX_TOOL_CALLS = 8
MAX_GRAPH_STEPS = 15
ACTIVE_TIMEOUT_SECONDS = 120
APPROVAL_EXPIRY_HOURS = 24

RunStatus = Literal[
    "PENDING", "RUNNING", "AWAITING_APPROVAL", "COMPLETED", "REJECTED", "FAILED"
]
TRANSITIONS = {
    "PENDING": frozenset({"RUNNING", "FAILED"}),
    "RUNNING": frozenset({"AWAITING_APPROVAL", "COMPLETED", "FAILED"}),
    "AWAITING_APPROVAL": frozenset({"PENDING", "REJECTED", "FAILED"}),
    "COMPLETED": frozenset(),
    "REJECTED": frozenset(),
    "FAILED": frozenset(),
}


class AgentError(Exception):
    """Only stable error codes; never embed provider responses or input data."""


def usable(value: str) -> str:
    if not value.strip() or any(ord(c) < 32 and c not in "\n\r\t" for c in value):
        raise ValueError("Invalid text")
    return value.strip()


Text = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=1600),
    AfterValidator(usable),
]
ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(usable),
]
SectionText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=600),
    AfterValidator(usable),
]


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, hide_input_in_errors=True
    )


class WorkflowInput(StrictModel):
    instruction: Text
    allow_cloud: bool = False


class StartWorkflow(StrictModel):
    workflow_type: Literal["knowledge_assistant"] = "knowledge_assistant"
    input: WorkflowInput
    idempotency_key: Annotated[ShortText, StringConstraints(max_length=100)]


class AgentState(StrictModel):
    version: Literal[1] = 1
    status: RunStatus = "PENDING"
    tool_calls: int = Field(default=0, ge=0, le=MAX_TOOL_CALLS)
    graph_steps: int = Field(default=0, ge=0, le=MAX_GRAPH_STEPS)

    def transition(self, status: RunStatus):
        if status not in TRANSITIONS[self.status]:
            raise AgentError("AGENT_INVALID_TRANSITION")
        return self.model_copy(update={"status": status})

    def step(self, *, tool=False):
        if self.status != "RUNNING":
            raise AgentError("AGENT_NOT_RUNNING")
        if self.graph_steps >= MAX_GRAPH_STEPS or (
            tool and self.tool_calls >= MAX_TOOL_CALLS
        ):
            raise AgentError("AGENT_BUDGET")
        return self.model_copy(
            update={
                "graph_steps": self.graph_steps + 1,
                "tool_calls": self.tool_calls + int(tool),
            }
        )


@dataclass(frozen=True)
class ToolScope:
    """Construct only from trusted authenticated context, never tool arguments."""

    actor_id: UUID
    workspace_id: UUID
    allow_cloud: bool = False

    def __post_init__(self):
        if not isinstance(self.actor_id, UUID) or not isinstance(
            self.workspace_id, UUID
        ):
            raise ValueError("Invalid scope")
        if type(self.allow_cloud) is not bool:
            raise ValueError("Invalid consent")


class KnowledgeSearchInput(StrictModel):
    query: Text
    limit: int = Field(default=5, ge=1, le=10)
    mode: Literal["hybrid", "dense", "sparse"] = "hybrid"


class DocumentSummaryInput(StrictModel):
    document_id: UUID
    focus: Text = "Summarize the most important documented facts."


class BusinessReportInput(StrictModel):
    title: ShortText
    objective: Text


class SourceRef(StrictModel):
    source_label: Label
    document_id: UUID
    chunk_id: UUID
    index_generation: int = Field(ge=0)
    filename: str
    source_locator: dict


class SearchHit(StrictModel):
    rank: int = Field(ge=1)
    score: float = Field(allow_inf_nan=False)
    document_id: UUID
    chunk_id: UUID
    filename: str
    index_generation: int = Field(ge=0)
    source_locator: dict
    text: str = Field(min_length=1, max_length=2000)


class KnowledgeSearchResult(StrictModel):
    mode: Literal["hybrid", "dense", "sparse"]
    score_kind: Literal["rrf", "cosine", "bm25"]
    items: tuple[SearchHit, ...] = Field(max_length=10)
    latency_ms: int = Field(ge=0)


class InferenceMeta(StrictModel):
    request_id: UUID
    provider: Literal["groq", "ollama"]
    model: str
    input_tokens: int | None = Field(ge=0)
    output_tokens: int | None = Field(ge=0)
    latency_ms: int = Field(ge=0)


class DocumentSummaryResult(StrictModel):
    status: Literal["COMPLETED", "INSUFFICIENT_EVIDENCE"]
    document_id: UUID
    summary: str
    sources: tuple[SourceRef, ...] = Field(max_length=5)
    total_chunks: int = Field(ge=0)
    selected_chunks: int = Field(ge=0, le=5)
    complete_document: bool
    usage: InferenceMeta | None = None


class ReportSection(StrictModel):
    text: SectionText
    source_labels: list[Label] = Field(max_length=5)


class ProviderReport(StrictModel):
    """Strict provider schema; source membership checked in report.py."""

    status: Literal["COMPLETED", "INSUFFICIENT_EVIDENCE"]
    executive_summary: ReportSection
    findings: list[ReportSection] = Field(max_length=4)
    recommendations: list[ReportSection] = Field(max_length=2)


class CitedSection(StrictModel):
    text: str
    source_labels: tuple[Label, ...]


class BusinessReportResult(StrictModel):
    title: ShortText
    status: Literal["COMPLETED", "INSUFFICIENT_EVIDENCE"]
    executive_summary: CitedSection
    findings: tuple[CitedSection, ...] = Field(max_length=4)
    recommendations: tuple[CitedSection, ...] = Field(max_length=2)
    sources: tuple[SourceRef, ...] = Field(max_length=5)
    usage: InferenceMeta | None = None
    evidence_scope: Literal["selected_workspace_passages"] = (
        "selected_workspace_passages"
    )
