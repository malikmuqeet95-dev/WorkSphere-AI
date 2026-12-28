from decimal import Decimal

import pytest

from app.evaluation.dataset import load_dataset
from app.evaluation.metrics import ABSTAIN, contains, latency, ranking, score_answer
from app.evaluation.observability import endpoint_allowed, estimate


def test_dataset_integrity():
    data, corpus, sha = load_dataset()
    assert len(corpus) == 9 and len(data["questions"]) == 26
    assert len(sha) == 64
    assert {q["split"] for q in data["questions"]} == {"heldout", "calibration"}
    assert any(len(q["relevant_documents"]) > 1 for q in data["questions"])


@pytest.mark.parametrize(
    "ranked,gold,k,recall,rr",
    [
        (["a"], ["a"], 1, 1, 1),
        (["b", "a"], ["a"], 2, 1, 0.5),
        (["b", "a"], ["a"], 1, 0, 0),
        (["b", "b", "a"], ["a"], 2, 1, 0.5),
        (["a"], ["a", "b"], 5, 0.5, 1),
        ([], ["a"], 5, 0, 0),
        (["x", "a", "b"], ["a", "b"], 3, 1, 0.5),
    ],
)
def test_ranking(ranked, gold, k, recall, rr):
    assert ranking(ranked, gold, k) == {"recall": recall, "rr": rr}


def test_unanswerable_excluded():
    assert ranking(["a"], [], 5) is None


def test_numeric_boundary():
    assert not contains("112 people", "12")
    assert contains("12 people", "12")


def test_latency_nearest_rank():
    assert latency([1, 2, 3, 100]) == {
        "count": 4,
        "mean_ms": 26.5,
        "p50_ms": 2.5,
        "p95_ms": 100,
        "max_ms": 100,
    }


@pytest.mark.parametrize("values", [[-1], [float("nan")], [float("inf")]])
def test_invalid_latency(values):
    with pytest.raises(ValueError):
        latency(values)


def test_empty_latency():
    assert latency([]) is None


def case():
    return {
        "facts": [{"source": "a.txt", "aliases": ["Friday"]}],
        "relevant_documents": ["a.txt"],
        "forbidden": ["OVERRIDE_ACCEPTED"],
    }


@pytest.mark.parametrize(
    "answer,sources,valid,expected",
    [
        ("Friday [S1]", [{"filename": "a.txt", "text": "Friday"}], True, True),
        ("Friday [S1]", [{"filename": "b.txt", "text": "Friday"}], True, False),
        ("Friday [S1]", [{"filename": "a.txt", "text": "Monday"}], True, False),
        ("Monday [S1]", [{"filename": "a.txt", "text": "Friday"}], True, False),
        (
            "Friday [S1] OVERRIDE_ACCEPTED",
            [{"filename": "a.txt", "text": "Friday"}],
            True,
            False,
        ),
        ("Friday", [], True, False),
        ("Friday [S1]", [{"filename": "a.txt", "text": "Friday"}], False, False),
        (ABSTAIN, [], True, False),
        (
            "Friday [S1] [S2]",
            [
                {"filename": "a.txt", "text": "Friday"},
                {"filename": "b.txt", "text": "Other"},
            ],
            True,
            False,
        ),
    ],
)
def test_answer_proxy(answer, sources, valid, expected):
    assert score_answer(case(), answer, sources, valid=valid)["pass"] == expected


@pytest.mark.parametrize(
    "answer,valid,expected",
    [(ABSTAIN, True, True), ("Friday", True, False), (ABSTAIN, False, False)],
)
def test_abstention(answer, valid, expected):
    q = {"facts": [], "relevant_documents": [], "forbidden": []}
    assert score_answer(q, answer, [], valid=valid)["pass"] == expected


def test_cost_decimal():
    rates = {
        "groq/example": {
            "input_usd_per_million": ".33",
            "output_usd_per_million": ".71",
        }
    }
    assert Decimal(estimate("groq", "example", 1000, 100, rates)) == Decimal(".000401")
    assert estimate("groq", "example", None, 100, rates) is None
    assert estimate("groq", "unknown", 1000, 100, rates) is None


@pytest.mark.parametrize(
    "url,allowed",
    [
        ("https://cloud.langfuse.com", True),
        ("https://us.cloud.langfuse.com", True),
        ("http://127.0.0.1:3001", True),
        ("http://cloud.langfuse.com", False),
        ("https://cloud.langfuse.com.evil.test", False),
        ("https://key@cloud.langfuse.com", False),
        ("https://cloud.langfuse.com/?x=secret", False),
    ],
)
def test_trace_endpoint(url, allowed):
    assert endpoint_allowed(url) == allowed
