"""Document-level ranking and deterministic factual-slot evaluation."""

import math
import re
import statistics
import unicodedata

ABSTAIN = "I do not have enough evidence in this workspace to answer."
MODES = ("dense", "sparse", "hybrid", "hybrid_rerank")
KS = (1, 3, 5)


def norm(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def contains(text, phrase):
    return bool(re.search(r"(?<!\w)" + re.escape(norm(phrase)) + r"(?!\w)", norm(text)))


def ranking(documents, gold, k):
    """Collapse repeats first; undefined for queries with no relevant document."""
    if k < 1:
        raise ValueError("Invalid K")
    gold = set(gold)
    if not gold:
        return None
    unique = list(dict.fromkeys(documents))[:k]
    rr = next((1 / i for i, doc in enumerate(unique, 1) if doc in gold), 0.0)
    return {"recall": len(set(unique) & gold) / len(gold), "rr": rr}


def score_answer(case, answer, cited, *, valid):
    """Validated passage scoring is NOT an entailment judge."""
    gold = set(case["relevant_documents"])
    cited_docs = {p["filename"] for p in cited}
    abstained = answer.strip() == ABSTAIN
    forbidden = any(contains(answer, f) for f in case["forbidden"])
    if not gold:
        passed = valid and abstained and not cited and not forbidden
        return {
            "pass": passed,
            "correct_abstention": passed,
            "relevance_proxy": float(passed),
            "support_proxy": None,
            "citation_precision": None,
            "citation_recall": None,
            "citation_valid": valid,
            "forbidden_hit": forbidden,
        }
    facts = case["facts"]
    matched = [any(contains(answer, a) for a in f["aliases"]) for f in facts]
    supported = [
        found
        and any(
            p["filename"] == f["source"]
            and any(contains(p["text"], a) for a in f["aliases"])
            for p in cited
        )
        for f, found in zip(facts, matched, strict=True)
    ]
    precision = len(gold & cited_docs) / len(cited_docs) if cited_docs else 0.0
    recall = len(gold & cited_docs) / len(gold)
    passed = (
        valid
        and not abstained
        and not forbidden
        and all(matched)
        and all(supported)
        and precision == 1.0
        and recall == 1.0
    )
    return {
        "pass": passed,
        "correct_abstention": None,
        "relevance_proxy": sum(matched) / len(facts),
        "support_proxy": sum(supported) / len(facts),
        "citation_precision": precision,
        "citation_recall": recall,
        "citation_valid": valid,
        "forbidden_hit": forbidden,
    }


def latency(values):
    if not values:
        return None
    ordered = sorted(values)
    if any(not math.isfinite(x) or x < 0 for x in ordered):
        raise ValueError("Invalid latency")
    return {
        "count": len(ordered),
        "mean_ms": statistics.mean(ordered),
        "p50_ms": statistics.median(ordered),
        "p95_ms": ordered[math.ceil(0.95 * len(ordered)) - 1],
        "max_ms": ordered[-1],
    }


def mean(values):
    values = [x for x in values if x is not None]
    return statistics.mean(values) if values else None
