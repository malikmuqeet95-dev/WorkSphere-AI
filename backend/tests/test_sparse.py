from uuid import uuid4

import pytest
from phase9_fixtures import fake_encoder, memory_index, point

from app.ingestion.embeddings import ModelUnavailable
from app.retrieval.sparse import retrieve_sparse, sparse_vector


def test_sparse_query_sorted():
    vec = sparse_vector("policy", fake_encoder(indices=(9, 2), weights=(1, 1)))
    assert vec.indices == [2, 9] and vec.values == [1, 1]


@pytest.mark.parametrize(
    "indices,weights",
    [
        ((7, 7), (1, 1)),
        ((-1,), (1,)),
        ((7,), (0,)),
        ((7,), (float("nan"),)),
        ((7, 8), (1,)),
    ],
)
def test_bad_sparse_rejected(indices, weights):
    with pytest.raises(ModelUnavailable):
        sparse_vector("policy", fake_encoder(indices=indices, weights=weights))


def test_empty_sparse_no_query():
    enc = fake_encoder(indices=(), weights=())
    assert sparse_vector("the", enc) is None
    assert retrieve_sparse(None, uuid4(), {uuid4(): 1}, "the", 5, enc) == []


def test_sparse_keyword_matches_and_scope():
    index = memory_index()
    try:
        wid, did = uuid4(), uuid4()
        a = point(index, wid, did, 2, terms=(7,), weights=(3.0,))
        b = point(index, wid, did, 2, terms=(7,), weights=(1.0,))
        point(index, wid, did, 2, terms=(8,))
        point(index, wid, did, 1, weights=(9.0,))
        point(index, uuid4(), did, 2, weights=(9.0,))
        result = retrieve_sparse(index, wid, {did: 2}, "policy", 5, fake_encoder())
        assert [x.chunk_id for x in result] == [a, b]
        assert result[0].score > result[1].score > 0
    finally:
        index.client.close()
