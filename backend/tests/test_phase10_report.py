import json
from uuid import uuid4

import pytest
from test_phase9_rerank import passage

from app.agents import knowledge, report, runner
from app.agents.contracts import AgentError, ToolScope
from app.llm.config import LLMSettings
from app.llm.errors import LLMError
from app.llm.types import GenerationResult, Usage
from app.retrieval.context import ABSTAIN, build_context
from app.retrieval.rerank import Reranked


def generation(content, finish="stop"):
    return GenerationResult(
        request_id=uuid4(),
        provider="groq",
        model="test",
        content=json.dumps(content) if isinstance(content, dict) else content,
        finish_reason=finish,
        usage=Usage(input_tokens=10, output_tokens=20),
        latency_ms=1,
    )


def section(text="Friday", labels=None):
    return {"text": text, "source_labels": ["S1"] if labels is None else labels}


def data():
    return {
        "status": "COMPLETED",
        "executive_summary": section(),
        "findings": [section()],
        "recommendations": [],
    }


@pytest.fixture
def ground():
    return build_context("Which day?", [Reranked(passage("Team lunch is Friday."), 5)])


def test_valid_report_binds_citations(ground):
    result = report.validate_report("Lunch", generation(data()), ground)
    assert result.executive_summary.text == "Friday [S1]"
    assert result.findings[0].source_labels == ("S1",)
    assert result.sources[0].document_id == ground.sources[0].document_id
    assert result.usage.output_tokens == 20


@pytest.mark.parametrize(
    "bad_section",
    [
        section(labels=["S2"]),
        section(labels=["S1", "S1"]),
        section(labels=[]),
        section("Friday [S2]"),
        section("Friday [S 1]"),
        section(ABSTAIN),
    ],
)
def test_invalid_section_cannot_escape(ground, bad_section):
    payload = data()
    payload["findings"] = [bad_section]
    with pytest.raises(LLMError, match="LLM_BAD_RESPONSE"):
        report.validate_report("Lunch", generation(payload), ground)


def test_empty_findings(ground):
    payload = data()
    payload["findings"] = []
    with pytest.raises(LLMError, match="LLM_BAD_RESPONSE"):
        report.validate_report("Lunch", generation(payload), ground)


@pytest.mark.parametrize(
    "content, finish",
    [
        (data(), "length"),
        ('{"status":"COMPLETED","status":"COMPLETED"}', "stop"),
        ("not JSON", "stop"),
    ],
)
def test_bad_provider_output(ground, content, finish):
    with pytest.raises(LLMError, match="LLM_BAD_RESPONSE"):
        report.validate_report("Lunch", generation(content, finish), ground)


def test_abstain_is_citation_free(ground):
    payload = {
        "status": "INSUFFICIENT_EVIDENCE",
        "executive_summary": section(ABSTAIN, []),
        "findings": [],
        "recommendations": [],
    }
    result = report.validate_report("Lunch", generation(payload), ground)
    assert result.status == "INSUFFICIENT_EVIDENCE" and not result.sources
    payload["findings"] = [section()]
    with pytest.raises(LLMError, match="LLM_BAD_RESPONSE"):
        report.validate_report("Lunch", generation(payload), ground)


def dispatcher(allow=False):
    return runner.ReadOnlyTools(
        None,
        ToolScope(uuid4(), uuid4(), allow),
        LLMSettings(
            llm_provider="groq",
            llm_allow_cloud=True,
            groq_api_key="synthetic",
            _env_file=None,
        ),
    )


def test_dispatcher_search_no_cloud(monkeypatch):
    monkeypatch.setattr(knowledge, "search_knowledge", lambda *args: "result")
    r = dispatcher()
    for _ in range(8):
        assert r.invoke("search_knowledge", {"query": "policy"}) == "result"
    with pytest.raises(AgentError, match="AGENT_BUDGET"):
        r.invoke("search_knowledge", {"query": "policy"})
    assert r.complete().status == "COMPLETED"


def test_dispatcher_protected_and_bad_arguments():
    r = dispatcher()
    with pytest.raises(AgentError, match="AGENT_TOOL_NOT_ALLOWED"):
        r.invoke("create_internal_request", {})
    with pytest.raises(AgentError, match="AGENT_INVALID_ARGUMENTS"):
        r.invoke("search_knowledge", {"query": "policy", "actor_id": str(uuid4())})


def test_provider_requires_scope_consent(monkeypatch):
    monkeypatch.setattr(
        knowledge, "summarize_document", lambda f, s, a, settings: settings()
    )
    with pytest.raises(AgentError, match="AGENT_CLOUD_CONSENT_REQUIRED"):
        dispatcher().invoke("summarize_document", {"document_id": str(uuid4())})
    assert (
        dispatcher(True)
        .invoke("summarize_document", {"document_id": str(uuid4())})
        .llm_provider
        == "groq"
    )


def test_deadline(monkeypatch):
    monkeypatch.setattr(runner, "monotonic", lambda: 0)
    r = dispatcher()
    monkeypatch.setattr(runner, "monotonic", lambda: 121)
    with pytest.raises(AgentError, match="AGENT_TIMEOUT"):
        r.invoke("search_knowledge", {"query": "x"})
