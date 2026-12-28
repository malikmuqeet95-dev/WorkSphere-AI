"""Planner contract and actual LangGraph routing with synthetic tool doubles."""

from time import monotonic
from uuid import uuid4

import pytest

from app.agents.contracts import AgentError, KnowledgeSearchResult, ToolScope
from app.agents.workflow_contracts import WorkflowIntent
from app.agents.workflow_graph import execute_graph, plan_read, selected_plan
from app.llm.config import LLMSettings
from app.llm.errors import LLMError
from app.llm.types import GenerationResult, Usage

SETTINGS = LLMSettings(llm_provider="ollama", llm_model="qwen2.5:1.5b", _env_file=None)


def provider_output(content, reason="stop"):
    return GenerationResult(
        request_id=uuid4(),
        provider="ollama",
        model="qwen2.5:1.5b",
        content=content,
        usage=Usage(input_tokens=20, output_tokens=7),
        latency_ms=5,
        finish_reason=reason,
    )


@pytest.mark.parametrize(
    "content",
    [
        '{"tool":"create_internal_request"}',
        '{"tool":"summarize_document"}',
        '{"tool":"search_knowledge","actor_id":"forged"}',
        '{"tool":"generate_report","tool":"search_knowledge"}',
        "not JSON",
    ],
)
def test_planner_rejects_untrusted_output(monkeypatch, content):
    class Provider:
        def complete(self, *args, **kwargs):
            return provider_output(content)

    monkeypatch.setattr(
        "app.agents.workflow_graph.build_provider", lambda settings: Provider()
    )
    with pytest.raises(LLMError, match="LLM_BAD_RESPONSE"):
        plan_read(WorkflowIntent(instruction="Test"), SETTINGS, monotonic() + 60)


def test_planner_uses_trusted_arguments(monkeypatch):
    class Provider:
        def complete(self, request, *, schema):
            assert "create_internal_request" not in schema["properties"]["tool"]["enum"]
            return provider_output('{"tool":"generate_report"}')

    monkeypatch.setattr(
        "app.agents.workflow_graph.build_provider", lambda settings: Provider()
    )
    plan, meta = plan_read(
        WorkflowIntent(instruction="Lunch policy"), SETTINGS, monotonic() + 60
    )
    assert plan.tool == "generate_report"
    assert plan.arguments == {"title": "Workspace report", "objective": "Lunch policy"}
    assert meta.input_tokens == 20


def test_cloud_opt_in_is_required(monkeypatch):
    settings = LLMSettings(
        llm_provider="groq",
        llm_allow_cloud=True,
        groq_api_key="test-key-not-real",
        _env_file=None,
    )
    monkeypatch.setattr(
        "app.agents.workflow_graph.build_provider",
        lambda *_: pytest.fail("provider called"),
    )
    with pytest.raises(AgentError, match="AGENT_CLOUD_CONSENT_REQUIRED"):
        plan_read(WorkflowIntent(instruction="Test"), settings, monotonic() + 60)


def test_selected_summary_uuid_never_model_supplied():
    doc = uuid4()
    intent = WorkflowIntent(
        instruction="Summarize", operation="summarize_document", document_id=doc
    )
    assert selected_plan(intent, "summarize_document").arguments["document_id"] == str(
        doc
    )


def test_actual_graph_read(monkeypatch):
    pytest.importorskip("langgraph")
    calls = []

    def read(self, name, args):
        calls.append((name, args))
        return KnowledgeSearchResult(
            mode="hybrid", score_kind="rrf", items=(), latency_ms=0
        )

    monkeypatch.setattr("app.agents.workflow_graph.ReadOnlyTools.invoke", read)
    intent = WorkflowIntent(instruction="Friday", operation="search_knowledge")
    result = execute_graph(None, ToolScope(uuid4(), uuid4()), intent, SETTINGS)
    assert calls == [("search_knowledge", {"query": "Friday"})]
    assert result["result"]["tool"] == "search_knowledge"
    assert result["state"].tool_calls == 1 and result["state"].graph_steps == 3


def test_actual_graph_draft_no_provider_or_tool(monkeypatch):
    pytest.importorskip("langgraph")
    monkeypatch.setattr(
        "app.agents.workflow_graph.ReadOnlyTools.invoke",
        lambda *a: pytest.fail("read called"),
    )
    monkeypatch.setattr(
        "app.agents.workflow_graph.build_provider",
        lambda *a: pytest.fail("provider called"),
    )
    intent = WorkflowIntent.model_validate(
        {
            "instruction": "Draft",
            "operation": "prepare_internal_request",
            "request": {"title": "Synthetic", "description": "Test"},
        }
    )
    result = execute_graph(None, ToolScope(uuid4(), uuid4()), intent, SETTINGS)
    assert result["draft"] is True and result["state"].tool_calls == 0


def test_actual_graph_automatic_route(monkeypatch):
    pytest.importorskip("langgraph")
    from app.agents.evidence import usage

    plan = selected_plan(WorkflowIntent(instruction="Friday"), "search_knowledge")
    monkeypatch.setattr(
        "app.agents.workflow_graph.plan_read",
        lambda *a: (plan, usage(provider_output("{}"))),
    )
    monkeypatch.setattr(
        "app.agents.workflow_graph.ReadOnlyTools.invoke",
        lambda *a: KnowledgeSearchResult(
            mode="hybrid", score_kind="rrf", items=(), latency_ms=0
        ),
    )
    result = execute_graph(
        None,
        ToolScope(uuid4(), uuid4()),
        WorkflowIntent(instruction="Friday"),
        SETTINGS,
    )
    assert result["usage"][0]["operation"] == "agent_plan"
    assert result["result"]["tool"] == "search_knowledge"


def test_six_workflow_routes_bearer_protected():
    from app.main import app

    paths = app.openapi()["paths"]
    base = "/api/v1/workspaces/{wid}"
    expected = [
        ("/agent-runs", "post"),
        ("/agent-runs", "get"),
        ("/agent-runs/{rid}", "get"),
        ("/agent-runs/{rid}/approvals/{aid}/decision", "post"),
        ("/requests", "get"),
        ("/requests/{qid}", "get"),
    ]
    for path, method in expected:
        assert paths[base + path][method]["security"]
