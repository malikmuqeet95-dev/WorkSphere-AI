from types import SimpleNamespace
from uuid import uuid4

import pytest
from phase9_fixtures import axis, fake_encoder, memory_index, point

from app.ingestion.embeddings import DIMENSION, EMBEDDING_VERSION, ModelUnavailable
from app.ingestion.vectors import IndexUnavailable
from app.retrieval.common import QueryTooLong, check_index, parse_hit, scope_filter
from app.retrieval.dense import dense_vector, retrieve_dense


def test_dense_query_shape():
    assert dense_vector("policy", fake_encoder()) == axis()


@pytest.mark.parametrize(
    "values", [[1.0], [0.0] * DIMENSION, [float("nan")] * DIMENSION]
)
def test_invalid_dense_rejected(values):
    with pytest.raises(ModelUnavailable):
        dense_vector("policy", fake_encoder(dense=values))


def test_token_budget_rejected():
    with pytest.raises(QueryTooLong):
        dense_vector("word " * 257, fake_encoder())


def test_empty_scope_no_inference():
    assert retrieve_dense(None, uuid4(), {}, "test", 5) == []


def test_dense_cosine_and_exact_scope():
    index = memory_index()
    try:
        wid, did, other = uuid4(), uuid4(), uuid4()
        a = point(index, wid, did, 2, dense=axis(0.8, 0.6))
        b = point(index, wid, other, 1, dense=axis(0, 1))
        point(index, wid, did, 1)
        point(index, wid, other, 2)
        point(index, uuid4(), did, 2)
        hits = retrieve_dense(
            index, wid, {did: 2, other: 1}, "policy", 5, fake_encoder()
        )
        assert [x.chunk_id for x in hits] == [a, b]
        assert hits[0].score == pytest.approx(0.8)
    finally:
        index.client.close()


def test_incompatible_collection_fails_closed():
    index = SimpleNamespace(
        client=SimpleNamespace(get_collection=lambda *a: None), collection="missing"
    )
    with pytest.raises(IndexUnavailable):
        check_index(index)


def test_empty_filter_rejected():
    with pytest.raises(ValueError):
        scope_filter(uuid4(), {})


@pytest.mark.parametrize(
    "mutation",
    [
        "workspace_id",
        "document_id",
        "index_generation",
        "embedding_version",
        "chunk_id",
        "chunk_index",
        "score",
    ],
)
def test_reject_untrusted_hit(mutation):
    wid, did, cid = uuid4(), uuid4(), uuid4()
    p = dict(
        workspace_id=str(wid),
        document_id=str(did),
        chunk_id=str(cid),
        index_generation=1,
        embedding_version=EMBEDDING_VERSION,
        chunk_index=0,
    )
    hit = SimpleNamespace(id=str(cid), payload=p, score=0.8)
    assert parse_hit(hit, wid, {did: 1}) is not None
    if mutation == "score":
        hit.score = float("inf")
    else:
        p[mutation] = "invalid"
    assert parse_hit(hit, wid, {did: 1}) is None
