"""HTTP + disposable PostgreSQL + embedded Qdrant, mocked model inference."""

from functools import partial
from uuid import UUID, uuid4

import pytest
from phase9_fixtures import fake_encoder, memory_index, point
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from test_phase8_chat_postgres import ctx, engine, pytestmark

from app.api.v1.endpoints.chat import get_grounded_generator
from app.ingestion.embeddings import EMBEDDING_VERSION
from app.ingestion.lifecycle import clear_chunks
from app.llm.structured import StructuredAnswer, StructuredResult
from app.llm.types import GenerationResult, Usage
from app.main import app
from app.models.entities import Document, DocumentChunk, LLMUsageEvent, User
from app.retrieval.context import ABSTAIN, build_context
from app.retrieval.rerank import Reranked
from app.services import grounded, retrieval

assert ctx and engine and pytestmark


@pytest.fixture
def rag(ctx, engine, monkeypatch):
    api, owner, auth, base, cid, calls = ctx
    wid = UUID(base.split("/")[-1])
    did, chunk = uuid4(), uuid4()
    text = "Team lunch is on Friday."
    with Session(engine) as db, db.begin():
        db.add(
            Document(
                id=did,
                workspace_id=wid,
                uploaded_by=UUID(owner["id"]),
                filename="policy.pdf",
                mime_type="application/pdf",
                size_bytes=20,
                sha256=did.hex * 2,
                storage_key=str(did),
                status="READY",
                index_generation=1,
            )
        )
        db.flush()
        db.add(
            DocumentChunk(
                id=chunk,
                workspace_id=wid,
                document_id=did,
                chunk_index=0,
                content=text,
                token_count=6,
                source_locator={"start": {"page": 1}, "end": {"page": 1}},
                index_generation=1,
                embedding_version=EMBEDDING_VERSION,
            )
        )
    index = memory_index()
    point(index, wid, did, 1, cid=chunk)
    monkeypatch.setattr(
        retrieval,
        "search",
        partial(retrieval.search, index=index, encoder=fake_encoder()),
    )
    monkeypatch.setattr(grounded, "rerank", lambda q, p: [Reranked(x, 5) for x in p])
    generated = []

    def generate(settings, request, *, allowed_labels):
        generated.append(request)
        assert allowed_labels == ("S1",)
        assert text in request.messages[-1].content
        return StructuredResult(
            StructuredAnswer(answer="Friday [S1]", source_labels=["S1"]),
            GenerationResult(
                request_id=uuid4(),
                provider="groq",
                model="test",
                content="{}",
                finish_reason="stop",
                usage=Usage(input_tokens=10, output_tokens=3),
                latency_ms=1,
            ),
        )

    app.dependency_overrides[get_grounded_generator] = lambda: generate
    try:
        yield ctx, did, chunk, generated, generate
    finally:
        index.client.close()
        app.dependency_overrides.pop(get_grounded_generator, None)


def send(
    rag, *, request_id=None, mode="knowledge", question="Which day is team lunch?"
):
    (api, _, auth, base, cid, _), *_ = rag
    return api.post(
        f"{base}/conversations/{cid}/messages/stream",
        headers=auth,
        json={
            "content": question,
            "client_request_id": str(request_id or uuid4()),
            "mode": mode,
        },
    )


def history(rag):
    (api, _, auth, base, cid, _), *_ = rag
    return api.get(f"{base}/conversations/{cid}/messages", headers=auth).json()["items"]


@pytest.mark.parametrize("provider_answer", ["Friday [S1]", "Friday"])
def test_grounded_answer_citation_and_usage(rag, engine, provider_answer):
    def generate(*args, **kw):
        result = rag[4](*args, **kw)
        return StructuredResult(
            StructuredAnswer(answer=provider_answer, source_labels=["S1"]),
            result.generation,
        )

    app.dependency_overrides[get_grounded_generator] = lambda: generate
    r = send(rag)
    assert r.status_code == 200 and "event: done" in r.text and "Friday [S1]" in r.text
    msg = history(rag)[-1]
    assert msg["status"] == "COMPLETED" and msg["content"] == "Friday [S1]"
    assert msg["citations"][0]["document_id"] == str(rag[1])
    assert msg["citations"][0]["filename"] == "policy.pdf"
    with Session(engine) as db:
        event = db.scalar(
            select(LLMUsageEvent).where(LLMUsageEvent.trace_id == msg["id"])
        )
        assert event.operation == "rag_chat" and event.input_tokens == 10


def test_replay_citations_no_second_model_call_and_mode_conflict(rag):
    key = uuid4()
    assert "event: done" in send(rag, request_id=key).text
    assert '"source_label":"S1"' in send(rag, request_id=key).text
    assert len(rag[3]) == 1
    assert send(rag, request_id=key, mode="general").status_code == 409


def test_no_evidence_does_not_call_provider(rag, monkeypatch, engine):
    monkeypatch.setattr(grounded, "rerank", lambda q, p: [])
    assert ABSTAIN in send(rag).text
    msg = history(rag)[-1]
    assert msg["citations"] == [] and msg["status"] == "COMPLETED" and not rag[3]
    with Session(engine) as db:
        assert (
            db.scalar(select(LLMUsageEvent).where(LLMUsageEvent.trace_id == msg["id"]))
            is None
        )


def test_invalid_label_never_emitted(rag):
    def generate(*args, **kw):
        result = rag[4](*args, **kw)
        return StructuredResult(
            StructuredAnswer(answer="Made up [S2]", source_labels=["S2"]),
            result.generation,
        )

    app.dependency_overrides[get_grounded_generator] = lambda: generate
    r = send(rag)
    assert (
        "event: error" in r.text
        and "Made up" not in r.text
        and "event: delta" not in r.text
    )
    assert history(rag)[-1]["status"] == "FAILED"


def test_generation_changes_before_commit(rag, engine):
    def generate(*args, **kw):
        result = rag[4](*args, **kw)
        with engine.begin() as conn:
            conn.execute(
                update(Document).where(Document.id == rag[1]).values(index_generation=2)
            )
        return result

    app.dependency_overrides[get_grounded_generator] = lambda: generate
    r = send(rag)
    assert "event: error" in r.text and "event: delta" not in r.text
    assert history(rag)[-1]["citations"] == []


def test_deleted_source_history(rag, engine):
    assert "event: done" in send(rag).text
    wid = UUID(rag[0][3].split("/")[-1])
    with Session(engine) as db, db.begin():
        clear_chunks(db, wid, rag[1])
        db.execute(
            update(Document).where(Document.id == rag[1]).values(status="DELETING")
        )
    source = history(rag)[-1]["citations"][0]
    assert not source["is_valid"] and source["document_id"] is None


def test_general_history_does_not_reuse_grounded_content(rag):
    send(rag)
    assert "event: done" in send(rag, mode="general", question="hello").text
    general = rag[0][-1][-1]
    assert len(general.messages) == 2


def test_foreign_or_forged_source_is_rejected_before_provider(rag, monkeypatch):
    actual = grounded.prepare

    def forged(*args):
        g = actual(*args)
        return build_context(
            "question",
            [Reranked(g.sources[0].model_copy(update={"document_id": uuid4()}), 9)],
        )

    monkeypatch.setattr(grounded, "prepare", forged)
    r = send(rag)
    assert "event: error" in r.text and not rag[3]


def test_inactive_actor_during_provider_never_receives_answer(rag, engine):
    def generate(*args, **kw):
        result = rag[4](*args, **kw)
        with engine.begin() as conn:
            conn.execute(
                update(User)
                .where(User.id == UUID(rag[0][1]["id"]))
                .values(is_active=False)
            )
        return result

    app.dependency_overrides[get_grounded_generator] = lambda: generate
    r = send(rag)
    assert "event: error" in r.text and "event: delta" not in r.text
