"""Idempotent migration and model-cache initialization for the separate stack."""

import subprocess
import time


def main():
    from app.ingestion.embeddings import main as prepare_embeddings
    from app.ingestion.storage import ObjectStore
    from app.ingestion.vectors import VectorIndex
    from app.retrieval.rerank import load_reranker

    for attempt in range(12):
        try:
            ObjectStore().initialize()
            VectorIndex().ensure()
            break
        except Exception:
            if attempt == 11:
                raise SystemExit(
                    "[FAIL] Private storage/index bootstrap failed"
                ) from None
            time.sleep(5)
    print("[PASS] Authenticated bucket and compatible vector collection")
    subprocess.run(["alembic", "upgrade", "head"], check=True, timeout=120)
    subprocess.run(["alembic", "check"], check=True, timeout=120)
    print("[PASS] Migration and schema consistency")
    prepare_embeddings()
    model = load_reranker(download=True)
    scores = list(
        model.rerank("team lunch", ["team lunch Friday", "unrelated invoice"])
    )
    if len(scores) != 2:
        raise SystemExit("[FAIL] Cross-encoder cache preparation")
    del model
    cached = load_reranker(download=False)
    scores = list(
        cached.rerank("team lunch", ["team lunch Friday", "unrelated invoice"])
    )
    if len(scores) != 2 or not scores[0] > scores[1]:
        raise SystemExit("[FAIL] Local reranker relevance")
    print("[PASS] Offline reranker inference")
    print("[SUCCESS] Bootstrap completed; no provider calls or user data")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit(
            "[FAIL] Bootstrap failed; inspect private service status"
        ) from None
