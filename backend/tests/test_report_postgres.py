from uuid import UUID

import pytest
from sqlalchemy import update
from test_api_postgres import register_login
from test_knowledge_postgres import config, scoped
from test_rag_postgres import ctx, engine, pytestmark, rag
from test_report import data, generation

from app.agents import report
from app.agents.contracts import AgentError, BusinessReportInput, ToolScope
from app.models.entities import Document
from app.services import grounded
from app.services import workspace as workspace_service

assert rag and ctx and engine and pytestmark

ARGS = BusinessReportInput(title="Lunch policy", objective="Which day is team lunch?")


def test_report_real_scope(rag, engine, monkeypatch):
    factory, scope = scoped(rag, engine)

    class Provider:
        def __init__(self, settings):
            pass

        def complete(self, request, *, schema):
            assert "Team lunch is on Friday." in request.messages[-1].content
            assert schema["properties"]["executive_summary"]["properties"][
                "source_labels"
            ]["items"]["enum"] == ["S1"]
            return generation(data())

    monkeypatch.setattr(report, "GroqProvider", Provider)
    result = report.generate_report(factory, scope, ARGS, config)
    assert result.status == "COMPLETED" and result.sources[0].document_id == rag[1]


def test_report_no_evidence(rag, engine, monkeypatch):
    factory, scope = scoped(rag, engine)
    monkeypatch.setattr(grounded, "rerank", lambda q, p: [])
    result = report.generate_report(
        factory, scope, ARGS, lambda: pytest.fail("Provider called")
    )
    assert result.status == "INSUFFICIENT_EVIDENCE" and not result.sources


def test_report_foreign_actor(rag, engine):
    factory, scope = scoped(rag, engine)
    actor, _ = register_login(rag[0][0], "ReportOutsider")
    with pytest.raises(workspace_service.NotFound):
        report.generate_report(
            factory,
            ToolScope(UUID(actor["id"]), scope.workspace_id),
            ARGS,
            lambda: pytest.fail("Provider called"),
        )


def test_report_stale_after_generation(rag, engine, monkeypatch):
    factory, scope = scoped(rag, engine)

    class Provider:
        def __init__(self, settings):
            pass

        def complete(self, request, *, schema):
            with engine.begin() as conn:
                conn.execute(
                    update(Document)
                    .where(Document.id == rag[1])
                    .values(index_generation=2)
                )
            return generation(data())

    monkeypatch.setattr(report, "GroqProvider", Provider)
    with pytest.raises(AgentError, match="AGENT_STALE_EVIDENCE"):
        report.generate_report(factory, scope, ARGS, config)
