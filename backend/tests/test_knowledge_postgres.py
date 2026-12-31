"""Real disposable database and embedded Qdrant; controlled inference."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import sessionmaker
from test_api_postgres import register_login
from test_rag_postgres import ctx, engine, pytestmark, rag

from app.agents import knowledge
from app.agents.contracts import (
    AgentError,
    DocumentSummaryInput,
    KnowledgeSearchInput,
    ToolScope,
)
from app.ingestion.embeddings import EMBEDDING_VERSION
from app.llm.config import LLMSettings
from app.models.entities import AgentRun, Document, DocumentChunk, InternalRequest
from app.services import workspace as workspace_service

assert rag and ctx and engine and pytestmark


def scoped(rag, engine):
    _, owner, _, base, _, _ = rag[0]
    return sessionmaker(engine), ToolScope(
        UUID(owner["id"]), UUID(base.split("/")[-1]), True
    )


def config():
    return LLMSettings(
        llm_provider="groq",
        llm_allow_cloud=True,
        groq_api_key="synthetic",
        _env_file=None,
    )


def test_search_and_summary(rag, engine, monkeypatch):
    factory, scope = scoped(rag, engine)
    found = knowledge.search_knowledge(
        factory, scope, KnowledgeSearchInput(query="team lunch")
    )
    assert len(found.items) == 1 and found.items[0].document_id == rag[1]
    assert "Friday" in found.items[0].text
    monkeypatch.setattr(knowledge, "generate_structured", rag[4])
    with factory() as db:
        before = tuple(
            db.scalar(select(func.count()).select_from(m))
            for m in (AgentRun, InternalRequest)
        )
    result = knowledge.summarize_document(
        factory, scope, DocumentSummaryInput(document_id=rag[1]), config
    )
    assert result.status == "COMPLETED" and result.complete_document
    assert result.sources[0].document_id == rag[1] and "Friday [S1]" in result.summary
    assert result.usage.input_tokens == 10
    with factory() as db:
        assert before == tuple(
            db.scalar(select(func.count()).select_from(m))
            for m in (AgentRun, InternalRequest)
        )


def test_outsider_cannot_search_or_summarize(rag, engine, monkeypatch):
    factory, scope = scoped(rag, engine)
    actor, _ = register_login(rag[0][0], "AgentOutsider")
    outsider = ToolScope(UUID(actor["id"]), scope.workspace_id, True)
    monkeypatch.setattr(knowledge, "generate_structured", rag[4])
    with pytest.raises(workspace_service.NotFound):
        knowledge.search_knowledge(
            factory, outsider, KnowledgeSearchInput(query="team lunch")
        )
    with pytest.raises(workspace_service.NotFound):
        knowledge.summarize_document(
            factory, outsider, DocumentSummaryInput(document_id=rag[1]), config
        )
    assert not rag[3]


def test_unknown_document(rag, engine):
    factory, scope = scoped(rag, engine)
    with pytest.raises(workspace_service.NotFound):
        knowledge.document_snapshot(factory, scope, uuid4())


def test_empty_current_chunks(rag, engine):
    factory, scope = scoped(rag, engine)
    with engine.begin() as conn:
        conn.execute(
            update(Document).where(Document.id == rag[1]).values(index_generation=2)
        )
    result = knowledge.summarize_document(
        factory,
        scope,
        DocumentSummaryInput(document_id=rag[1]),
        lambda: pytest.fail("Provider called"),
    )
    assert (
        result.status == "INSUFFICIENT_EVIDENCE"
        and not result.sources
        and not result.complete_document
    )


def test_stale_evidence_after_generation(rag, engine, monkeypatch):
    factory, scope = scoped(rag, engine)

    def generate(*args, **kwargs):
        result = rag[4](*args, **kwargs)
        with engine.begin() as conn:
            conn.execute(
                update(Document).where(Document.id == rag[1]).values(status="DELETING")
            )
        return result

    monkeypatch.setattr(knowledge, "generate_structured", generate)
    with pytest.raises(AgentError, match="AGENT_STALE_EVIDENCE"):
        knowledge.summarize_document(
            factory, scope, DocumentSummaryInput(document_id=rag[1]), config
        )


def test_bounded_sample_is_not_full_coverage(rag, engine, monkeypatch):
    factory, scope = scoped(rag, engine)
    with factory() as db, db.begin():
        for i in range(1, 7):
            db.add(
                DocumentChunk(
                    id=uuid4(),
                    workspace_id=scope.workspace_id,
                    document_id=rag[1],
                    chunk_index=i,
                    content=f"Additional synthetic policy {i}.",
                    token_count=5,
                    source_locator={"start": {"page": i + 1}, "end": {"page": i + 1}},
                    index_generation=1,
                    embedding_version=EMBEDDING_VERSION,
                )
            )
    total, passages = knowledge.document_snapshot(factory, scope, rag[1])
    assert total == 7 and len(passages) == 5

    def generate(settings, request, *, allowed_labels):
        assert len(allowed_labels) == 5
        return rag[4](settings, request, allowed_labels=("S1",))

    monkeypatch.setattr(knowledge, "generate_structured", generate)
    result = knowledge.summarize_document(
        factory, scope, DocumentSummaryInput(document_id=rag[1]), config
    )
    assert (
        result.total_chunks == 7
        and result.selected_chunks == 5
        and not result.complete_document
    )
