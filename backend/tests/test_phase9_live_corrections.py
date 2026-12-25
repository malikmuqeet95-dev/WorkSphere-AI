"""Regression tests for the observed live negative sparse and reranking scores."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from qdrant_client import models
from test_phase9_rerank import passage

from app.ingestion.embeddings import EMBEDDING_VERSION
from app.ingestion.vectors import SPARSE
from app.llm.structured import StructuredAnswer
from app.retrieval.common import query_points
from app.retrieval.context import ABSTAIN, build_context, validate_grounded
from app.retrieval.rerank import MIN_SCORE, Reranked


def fake_hit(wid, did, *, score=-0.13329406, terms=(7,), weights=(1.0,), gen=1):
    cid = uuid4()
    return SimpleNamespace(
        id=str(cid),
        score=score,
        payload={
            "workspace_id": str(wid),
            "document_id": str(did),
            "chunk_id": str(cid),
            "chunk_index": 0,
            "index_generation": gen,
            "embedding_version": EMBEDDING_VERSION,
        },
        vector={SPARSE: models.SparseVector(indices=list(terms), values=list(weights))},
    )


def run_sparse(wid, did, points):
    def search(**kw):
        assert kw["with_vectors"] == [SPARSE]
        assert kw["query_filter"] is not None
        return SimpleNamespace(points=points)

    index = SimpleNamespace(
        client=SimpleNamespace(query_points=search), collection="test"
    )
    return query_points(
        index,
        wid,
        {did: 1},
        models.SparseVector(indices=[7], values=[1.0]),
        SPARSE,
        20,
    )


@pytest.mark.parametrize("score", [-0.13329406, 0.0, 0.14528556])
def test_signed_sparse_score_preserved(score):
    wid, did = uuid4(), uuid4()
    point = fake_hit(wid, did, score=score)
    hits = run_sparse(wid, did, [point])
    assert len(hits) == 1
    assert hits[0].score == score


def test_sparse_result_without_overlap_rejected():
    wid, did = uuid4(), uuid4()
    assert run_sparse(wid, did, [fake_hit(wid, did, terms=(8,), score=2)]) == []


def test_sparse_result_missing_vector_rejected():
    wid, did = uuid4(), uuid4()
    point = fake_hit(wid, did)
    point.vector = None
    assert run_sparse(wid, did, [point]) == []


def test_sparse_negative_not_authorization_bypass():
    wid, did = uuid4(), uuid4()
    points = [
        fake_hit(uuid4(), did),
        fake_hit(wid, uuid4()),
        fake_hit(wid, did, gen=2),
        fake_hit(wid, did, score=float("inf")),
    ]
    assert run_sparse(wid, did, points) == []


def test_signed_sparse_ordering_preserves_raw_rank():
    wid, did = uuid4(), uuid4()
    scores = [-0.13364972, -0.13329406, 0.14528556]
    hits = run_sparse(wid, did, [fake_hit(wid, did, score=s) for s in scores])
    assert [hit.score for hit in hits] == sorted(scores, reverse=True)


@pytest.mark.parametrize("score", [-6.398354, -5.713708, -5.22595, MIN_SCORE])
def test_calibrated_fallback_admits_measured_relevance(score):
    p = passage("Team lunch is on Friday.")
    result = build_context("What weekday is the group meal?", [Reranked(p, score)])
    assert result.sources == (p,) and result.request is not None


@pytest.mark.parametrize("score", [-11.190813, -11.377918, MIN_SCORE - 0.001])
def test_fallback_still_rejects_weak_hits(score):
    result = build_context("What is annual revenue?", [Reranked(passage(), score)])
    assert result.sources == () and result.request is None


def test_strict_primary_gate_preserved():
    strong, weak = passage("Friday"), passage("Other")
    result = build_context("Lunch?", [Reranked(strong, 8), Reranked(weak, -1)])
    assert result.sources == (strong,)


def test_relevant_passage_does_not_require_answer():
    result = build_context(
        "Who pays for lunch?", [Reranked(passage("Lunch is on Friday."), -1.227219)]
    )
    assert result.sources
    assert validate_grounded(
        StructuredAnswer(answer=ABSTAIN, source_labels=[]), result
    ) == (ABSTAIN, ())
