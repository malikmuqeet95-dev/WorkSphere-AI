from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.ingestion.embeddings import ModelUnavailable
from app.retrieval.rerank import rerank
from app.schemas.phase9 import Passage


def passage(text="Policy text", *, rank=1):
    return Passage(
        chunk_id=uuid4(),
        document_id=uuid4(),
        filename="policy.txt",
        chunk_index=0,
        index_generation=1,
        source_locator={"start": {"line": 1}, "end": {"line": 1}},
        text=text,
        rank=rank,
        score=0.03,
    )


def model(scores):
    return SimpleNamespace(rerank=lambda *args, **kwargs: iter(scores))


def test_rerank_changes_order():
    a, b, c = passage("a"), passage("b"), passage("c")
    result = rerank("question", [a, b, c], encoder=model([-1, 4, 2]))
    assert [x.passage for x in result] == [b, c, a]
    assert [x.score for x in result] == [4, 2, -1]


def test_ties_are_stable():
    p = [passage(), passage()]
    assert [
        x.passage.chunk_id for x in rerank("x", p, encoder=model([1, 1]))
    ] == sorted(x.chunk_id for x in p)


def test_no_candidates_no_model():
    assert rerank("x", []) == []


@pytest.mark.parametrize("scores", [[], [1, 2], [float("nan")], [float("inf")]])
def test_invalid_model_results(scores):
    with pytest.raises(ModelUnavailable):
        rerank("x", [passage()], encoder=model(scores))


def test_limit_and_duplicates():
    p = passage()
    with pytest.raises(ValueError):
        rerank("x", [p, p])
    with pytest.raises(ValueError):
        rerank("x", [passage() for _ in range(21)])


def test_model_receives_bounded_passage():
    def score(q, docs, **kw):
        assert q == "question" and len(docs[0]) == 2000
        assert kw["batch_size"] == 8
        return [2]

    r = rerank("question", [passage("x" * 3000)], encoder=SimpleNamespace(rerank=score))
    assert len(r[0].passage.text) == 3000
