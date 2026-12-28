"""Explicit, immutable allowlist. Protected writes are not callable tools."""

from dataclasses import dataclass
from types import MappingProxyType

from app.agents.contracts import (
    AgentError,
    BusinessReportInput,
    DocumentSummaryInput,
    KnowledgeSearchInput,
    StrictModel,
)


@dataclass(frozen=True)
class ToolSpec:
    id: str
    name: str
    description: str
    input_model: type[StrictModel]


TOOLS = MappingProxyType(
    {
        spec.name: spec
        for spec in (
            ToolSpec(
                "TOOL-001",
                "search_knowledge",
                "Search authorized READY evidence.",
                KnowledgeSearchInput,
            ),
            ToolSpec(
                "TOOL-002",
                "summarize_document",
                "Summarize a bounded document sample.",
                DocumentSummaryInput,
            ),
            ToolSpec(
                "TOOL-003",
                "generate_report",
                "Draft an evidence-grounded report.",
                BusinessReportInput,
            ),
        )
    }
)

# Reserved for protected action implementation, never dispatched in Steps 1–3.
PROTECTED_TOOLS = frozenset({"prepare_internal_request", "create_internal_request"})


def get_tool(name: str) -> ToolSpec:
    if not isinstance(name, str) or name not in TOOLS:
        raise AgentError("AGENT_TOOL_NOT_ALLOWED")
    return TOOLS[name]


def tool_schemas():
    return tuple(
        {
            "id": spec.id,
            "name": spec.name,
            "description": spec.description,
            "read_only": True,
            "parameters": spec.input_model.model_json_schema(),
        }
        for spec in TOOLS.values()
    )
