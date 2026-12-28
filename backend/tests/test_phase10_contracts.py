from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.agents.contracts import (
    AgentError,
    AgentState,
    BusinessReportInput,
    DocumentSummaryInput,
    KnowledgeSearchInput,
    StartWorkflow,
    ToolScope,
    WorkflowInput,
)
from app.agents.registry import get_tool, tool_schemas


def test_registry_only_read_tools():
    entries = tool_schemas()
    assert [x["id"] for x in entries] == ["TOOL-001", "TOOL-002", "TOOL-003"]
    assert all(
        x["read_only"] and x["parameters"]["additionalProperties"] is False
        for x in entries
    )
    for entry in entries:
        assert (
            not {"workspace_id", "actor_id", "allow_cloud", "approved"}
            & entry["parameters"]["properties"].keys()
        )


@pytest.mark.parametrize(
    "name",
    ["prepare_internal_request", "create_internal_request", "shell", "", None, []],
)
def test_unregistered_tools_blocked(name):
    with pytest.raises(AgentError, match="AGENT_TOOL_NOT_ALLOWED"):
        get_tool(name)


@pytest.mark.parametrize(
    "bad",
    [
        {"query": " "},
        {"query": "\x00"},
        {"query": "x", "limit": True},
        {"query": "x", "limit": 11},
        {"query": "x", "mode": "all"},
        {"query": "x", "workspace_id": str(uuid4())},
        {"query": "x", "actor_id": str(uuid4())},
        {"query": "x", "allow_cloud": True},
    ],
)
def test_invalid_search_arguments(bad):
    with pytest.raises(ValidationError):
        KnowledgeSearchInput.model_validate(bad)


def test_summary_uuid_and_report_validation():
    doc_id = uuid4()
    assert (
        DocumentSummaryInput.model_validate_json(
            '{"document_id":"' + str(doc_id) + '"}'
        ).document_id
        == doc_id
    )
    with pytest.raises(ValidationError):
        DocumentSummaryInput.model_validate_json('{"document_id":"bad"}')
    with pytest.raises(ValidationError):
        BusinessReportInput(title="x", objective=" ")


def test_workflow_contract_no_cloud_by_default():
    request = StartWorkflow(
        input=WorkflowInput(instruction="Find policy"), idempotency_key="request-1"
    )
    assert not request.input.allow_cloud
    with pytest.raises(ValidationError):
        StartWorkflow(input=request.input, idempotency_key="x" * 101)
    with pytest.raises(ValueError):
        ToolScope(str(uuid4()), uuid4())


def test_approval_resume_and_completion():
    state = AgentState().transition("RUNNING").step(tool=True)
    state = (
        state.transition("AWAITING_APPROVAL")
        .transition("PENDING")
        .transition("RUNNING")
    )
    assert state.tool_calls == 1
    assert state.transition("COMPLETED").status == "COMPLETED"


@pytest.mark.parametrize(
    "initial, target",
    [
        ("PENDING", "COMPLETED"),
        ("AWAITING_APPROVAL", "RUNNING"),
        ("COMPLETED", "RUNNING"),
        ("REJECTED", "PENDING"),
        ("FAILED", "RUNNING"),
    ],
)
def test_invalid_transition(initial, target):
    with pytest.raises(AgentError, match="AGENT_INVALID_TRANSITION"):
        AgentState(status=initial).transition(target)


def test_tool_and_graph_budget():
    state = AgentState().transition("RUNNING")
    for _ in range(8):
        state = state.step(tool=True)
    with pytest.raises(AgentError, match="AGENT_BUDGET"):
        state.step(tool=True)
    for _ in range(7):
        state = state.step()
    assert state.graph_steps == 15
    with pytest.raises(AgentError, match="AGENT_BUDGET"):
        state.step()
    with pytest.raises(AgentError, match="AGENT_NOT_RUNNING"):
        AgentState().step()
