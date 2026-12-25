from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.retrieval.common import Candidate
from app.retrieval.fusion import fuse
from app.schemas.phase9 import SearchRequest


def hit(cid, score):
    return Candidate(cid, uuid4(), 1, 0, score)


def test_rrf_overlap_and_duplicate():
    a, b, c = uuid4(), uuid4(), uuid4()
    result = fuse(
        [hit(a, 0.9), hit(b, 0.8), hit(b, 0.8)], [hit(c, 10), hit(b, 9)], "hybrid"
    )
    assert result[0].chunk_id == b
    assert result[0].score == pytest.approx(2 / 62)
    assert result[0].dense_rank == result[0].sparse_rank == 2
    assert len(result) == 3


def test_rrf_tie_stable_and_empty():
    a, b = UUID(int=1), UUID(int=2)
    assert [x.chunk_id for x in fuse([hit(b, 1)], [hit(a, 99)], "hybrid")] == [a, b]
    assert fuse([], [], "hybrid") == []


@pytest.mark.parametrize("mode", ["dense", "sparse"])
def test_branch_diagnostics(mode):
    a, b = uuid4(), uuid4()
    r = fuse([hit(a, 0.8)], [hit(b, 10)], mode)
    assert len(r) == 1 and r[0].chunk_id == (a if mode == "dense" else b)
    assert r[0].score == (0.8 if mode == "dense" else 10)


@pytest.mark.parametrize(
    "payload",
    [
        {"query": " "},
        {"query": "a" * 2001},
        {"query": "x", "limit": 21},
        {"query": "x", "limit": True},
        {"query": "x", "mode": "invalid"},
        {"query": "x", "workspace_id": "spoof"},
        {"query": "\x00x"},
    ],
)
def test_schema_rejects_bad_request(payload):
    with pytest.raises(ValidationError):
        SearchRequest.model_validate(payload)


def test_default_hybrid():
    r = SearchRequest(query="  benefits  ")
    assert (r.query, r.mode, r.limit) == ("benefits", "hybrid", 5)
