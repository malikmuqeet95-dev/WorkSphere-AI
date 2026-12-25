"""Synthetic local model checks. No cloud calls or project data changes."""
import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


def diagnose():
    from app.ingestion.embeddings import get_encoder
    from app.retrieval.sparse import sparse_vector

    enc = get_encoder()
    document = list(enc.sparse.embed(["WorkSphere test policy: team lunch is on Friday."]))[0]
    indexed_terms = {int(i) for i in document.indices}
    for query in ("Friday", "lunch", "team lunch"):
        vec = sparse_vector(query, enc)
        terms = set(vec.indices) if vec is not None else set()
        print(f"{query!r}: query_terms={len(terms)}, synthetic_overlap={len(terms & indexed_terms)}")
        if not terms:
            print("  [INFO] The current analyzer removed all query terms.")
    print("No documents or vectors changed.")


def smoke(prewarm):
    from app.retrieval.rerank import MODEL, MIN_SCORE, get_reranker, load_reranker

    if prewarm:
        loaded = load_reranker(download=True)
        del loaded
    model = get_reranker()
    scores = list(model.rerank("Which day is team lunch?", [
        "WorkSphere test policy: team lunch is on Friday.",
        "Mercury is the closest planet to the Sun.",
    ], batch_size=2))
    assert len(scores) == 2 and all(math.isfinite(float(s)) for s in scores)
    print(f"Model: {MODEL}")
    print(f"Relevant score: {scores[0]:.6f}")
    print(f"Unrelated score: {scores[1]:.6f}")
    print(f"Initial gate: {MIN_SCORE}")
    if not (scores[0] > scores[1] and scores[0] >= MIN_SCORE > scores[1]):
        raise SystemExit("[FAIL] Synthetic relevance gate needs review; do not lower threshold blindly.")
    print("[PASS] Local cross-encoder ranks relevant evidence above unrelated evidence.")
    print("[PASS] Synthetic relevance gate passed. Model cache available.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["diagnose", "prewarm", "smoke"])
    args = parser.parse_args()
    try:
        if args.action == "diagnose":
            diagnose()
        else:
            smoke(args.action == "prewarm")
    except Exception:
        sys.exit("[FAIL] Local model verification failed; details suppressed.")
