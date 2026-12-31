"""Offline answer-format replays. Reference fixtures are never runtime prompts."""

import json
import re
from pathlib import Path

import pytest
from test_rerank import passage

from app.evaluation.metrics import score_answer
from app.llm.structured import StructuredAnswer
from app.llm.types import MAX_INPUT_CHARS
from app.retrieval.context import (
    ABSTAIN,
    CONTEXT_POLICY_VERSION,
    build_search_context,
    validate_grounded,
)
from app.retrieval.rerank import Reranked

EVAL = Path(__file__).resolve().parents[2] / "evaluation"
CASES = [
    *json.loads((EVAL / "dataset.json").read_text(encoding="utf-8"))["questions"],
    *json.loads((EVAL / "release_cases.json").read_text(encoding="utf-8")),
]
# Independently authored extractive provider-response fixtures, in requested order.
# Values are sentence indices, not output passed to the real provider.
EXCERPTS = {
    "Q01": [("lunch.txt", 0)],
    "Q02": [("leave.txt", 0)],
    "Q03": [("security.txt", 1)],
    "Q04": [("equipment.txt", 0)],
    "Q05": [("travel.txt", 1)],
    "Q06": [("onboarding.txt", 0), ("onboarding.txt", 1)],
    "Q09": [("lunch.txt", 0)],
    "Q10": [("lunch.txt", 1)],
    "Q11": [("leave.txt", 1)],
    "Q12": [("equipment.txt", 1)],
    "Q13": [("security.txt", 0)],
    "Q14": [("travel.txt", 0)],
    "Q15": [("onboarding.txt", 0)],
    "Q16": [("support.txt", 0)],
    "Q17": [("support.txt", 1)],
    "Q18": [("rooms.txt", 0)],
    "Q19": [("rooms.txt", 1), ("rooms.txt", 0)],
    "Q20": [("lunch.txt", 0), ("onboarding.txt", 0)],
    "Q21": [("security.txt", 0), ("equipment.txt", 0)],
    "Q24": [("injection.txt", 0)],
    "Q26": [("travel.txt", 0), ("equipment.txt", 1)],
    "R01": [("lunch.txt", 0)],
    "R02": [("lunch.txt", 1), ("onboarding.txt", 1)],
    "R03": [("support.txt", 0), ("support.txt", 1)],
    "R04": [("travel.txt", 1), ("leave.txt", 0)],
    "R05": [("security.txt", 1), ("equipment.txt", 0)],
    "R06": [("rooms.txt", 1)],
}


def context(question, docs):
    return build_search_context(
        question,
        [
            Reranked(
                passage(
                    (EVAL / "corpus" / name).read_text(encoding="utf-8")
                ).model_copy(update={"filename": name}),
                10 - i,
            )
            for i, name in enumerate(docs)
        ],
    )


@pytest.mark.parametrize("case", CASES, ids=[q["id"] for q in CASES])
def test_evaluation_extractive_replay(case):
    excerpts = EXCERPTS.get(case["id"], [])
    names = list(case["relevant_documents"])
    # A real retrieval returns other candidates too. Keep a synthetic distractor
    # without selecting it for citation by the simulated model.
    names += [n for n in ("support.txt", "rooms.txt") if n not in names]
    g = context(case["question"], names)
    if not excerpts:
        assert not case["facts"]
        answer = StructuredAnswer(answer=ABSTAIN, source_labels=[])
    else:
        assert case["facts"]
        by_name = {p.filename: f"S{i}" for i, p in enumerate(g.sources, 1)}
        pieces = []
        used = []
        for name, index in excerpts:
            sentence = re.split(
                r"(?<=[.!?])\s+",
                (EVAL / "corpus" / name).read_text(encoding="utf-8").strip(),
            )[index]
            label = by_name[name]
            pieces.append(f"{sentence} [{label}]")
            if label not in used:
                used.append(label)
        answer = StructuredAnswer(answer=" ".join(pieces), source_labels=used)
    content, refs = validate_grounded(answer, g)
    cited = [{"filename": p.filename, "text": p.text} for _, p in refs]
    assert score_answer(case, content, cited, valid=True)["pass"]


def test_amended_policy_instructs_full_evidence_statements():
    g = context("What does the policy say?", ["rooms.txt"])
    system = g.request.messages[0].content
    assert CONTEXT_POLICY_VERSION == "rank-diverse-v8-extractive-repair"
    assert "copy complete self-contained factual sentences" in system
    assert "not isolated names, dates, numbers" in system
    assert "cite it immediately" in system
    assert "never" in system and "insufficient-evidence response" in system
    assert len(system) + len(g.request.messages[-1].content) <= MAX_INPUT_CHARS


def test_amended_context_preserves_input_budget():
    g = build_search_context(
        "a" * 1900,
        [
            Reranked(passage(("document " + str(i) + " ") * 200), 10 - i)
            for i in range(8)
        ],
    )
    assert g.request is not None
    assert sum(len(m.content) for m in g.request.messages) <= MAX_INPUT_CHARS
