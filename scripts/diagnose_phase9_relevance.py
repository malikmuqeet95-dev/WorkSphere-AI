import argparse
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "backend"),
)

from sqlalchemy import select, and_

from app.db.session import get_session_factory
from app.models.entities import Document, DocumentChunk
from app.ingestion.embeddings import get_encoder, EMBEDDING_VERSION
from app.ingestion.vectors import VectorIndex, SPARSE
from app.retrieval.sparse import sparse_vector
from app.retrieval.common import (
    scope_filter,
    check_index,
    query_points,
    parse_hit,
)
from app.retrieval.rerank import get_reranker


def load_workspace(wid):
    with get_session_factory()() as db:
        ready = dict(
            db.execute(
                select(Document.id, Document.index_generation)
                .where(
                    Document.workspace_id == wid,
                    Document.status == "READY",
                )
            ).all()
        )

        rows = db.execute(
            select(
                DocumentChunk.id,
                DocumentChunk.content,
                Document.filename,
            )
            .join(
                Document,
                and_(
                    Document.id == DocumentChunk.document_id,
                    Document.workspace_id == DocumentChunk.workspace_id,
                ),
            )
            .where(
                DocumentChunk.workspace_id == wid,
                Document.status == "READY",
                DocumentChunk.index_generation == Document.index_generation,
                DocumentChunk.embedding_version == EMBEDDING_VERSION,
            )
            .limit(101)
        ).all()

    if not rows:
        raise RuntimeError("No ready chunks")

    if len(rows) > 100:
        raise RuntimeError("Use a small synthetic test workspace")

    return ready, rows


def sparse_audit(wid, ready, rows):
    print("\n" + "=" * 60)
    print("PART A - STORED SPARSE VECTOR AUDIT")
    print("=" * 60)

    encoder = get_encoder()
    index = VectorIndex()

    try:
        check_index(index)

        ids = [str(row.id) for row in rows]

        points = index.client.retrieve(
            collection_name=index.collection,
            ids=ids,
            with_payload=True,
            with_vectors=[SPARSE],
        )

        point_map = {str(point.id): point for point in points}

        print("Expected chunks:", len(rows))
        print("Qdrant points returned:", len(points))

        fresh = list(
            encoder.sparse.embed(
                [row.content for row in rows],
                batch_size=32,
            )
        )

        for question in ("Friday", "friday", "lunch", "team lunch"):

            print("\nQuery:", question)

            vector = sparse_vector(question, encoder)

            if vector is None:
                print("[FAIL] Query embedding is empty")
                continue

            terms = set(vector.indices)

            print("Query term count:", len(terms))

            for row, encoded in zip(rows, fresh, strict=True):

                point = point_map.get(str(row.id))

                if point is None:
                    print(row.filename, "| Missing Qdrant point")
                    continue

                payload = point.payload or {}

                if (
                    payload.get("workspace_id") != str(wid)
                    or payload.get("embedding_version") != EMBEDDING_VERSION
                    or payload.get("index_generation")
                    != ready.get(UUID(payload["document_id"]))
                ):
                    print("[FAIL] Scoped vector identity mismatch")
                    continue

                stored = (point.vector or {}).get(SPARSE)

                fresh_terms = {int(i) for i in encoded.indices}

                stored_terms = (
                    set(stored.indices)
                    if stored is not None
                    else set()
                )

                print(
                    row.filename,
                    "| fresh overlap:", len(terms & fresh_terms),
                    "| stored overlap:", len(terms & stored_terms),
                )

            raw = index.client.query_points(
                collection_name=index.collection,
                query=vector,
                using=SPARSE,
                query_filter=scope_filter(wid, ready),
                limit=20,
                with_payload=True,
                with_vectors=False,
                timeout=10,
            ).points

            print("Raw Qdrant hits:", len(raw))
            print(
                "Raw scores:",
                [round(hit.score, 8) for hit in raw],
            )

            valid = sum(
                parse_hit(hit, wid, ready) is not None
                for hit in raw
            )

            print("Valid scoped hits:", valid)

            accepted = query_points(
                index,
                wid,
                ready,
                vector,
                SPARSE,
                20,
            )

            print("Application-accepted hits:", len(accepted))

    finally:
        index.client.close()


def relevance_audit(rows):
    print("\n" + "=" * 60)
    print("PART B - CROSS-ENCODER CALIBRATION")
    print("=" * 60)

    reranker = get_reranker()

    passages = list(
        dict.fromkeys(row.content[:2000] for row in rows)
    )

    questions = {
        "ANSWERABLE": [
            "Which day is team lunch?",
            "When is the team lunch?",
            "What day does the team have lunch?",
            "When are staff members scheduled to eat together?",
            "On which day do colleagues share a meal?",
            "What weekday is the group meal scheduled for?",
        ],
        "UNRELATED": [
            "What is the company's annual revenue?",
            "How far is the Moon from Earth?",
            "What is the capital of France?",
            "How does a diesel engine work?",
            "What is the budget for a lunar base?",
            "Which programming language is used for Android?",
        ],
        "RELATED_BUT_UNANSWERABLE": [
            "What time does team lunch start?",
            "Where is the team lunch held?",
            "Who pays for team lunch?",
            "What food is served at team lunch?",
        ],
    }

    results = {}

    for category, queries in questions.items():

        print("\nCATEGORY:", category)

        category_scores = []

        for query in queries:

            scores = [
                float(score)
                for score in reranker.rerank(
                    query,
                    passages,
                    batch_size=8,
                )
            ]

            if not scores:
                raise RuntimeError("No reranking results")

            highest = max(scores)

            category_scores.append(highest)

            print("Query:", query)
            print("Scores:", [round(score, 6) for score in scores])
            print("Highest score:", round(highest, 6))

        results[category] = category_scores

    print("\n" + "-" * 60)
    print("CALIBRATION SUMMARY")

    positive_min = min(results["ANSWERABLE"])
    negative_max = max(results["UNRELATED"])

    print("Lowest answerable-query score:", round(positive_min, 6))
    print("Highest unrelated-query score:", round(negative_max, 6))

    if positive_min > negative_max:

        candidate = (positive_min + negative_max) / 2

        print("Provisional separating threshold:", round(candidate, 6))
        print("[INFO] Small-fixture candidate only; not applied.")

    else:
        print("[NOTICE] No clean separation using a single threshold.")
        print("Consider query rewriting or improved relevance modelling.")

    print("Related but unanswerable questions require separate evaluation.")
    print("No relevance settings changed.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace-id", required=True, type=UUID)
    args = parser.parse_args()

    print("=" * 60)
    print("WORKSPHERE AI - PHASE 9 RELEVANCE DIAGNOSTIC")
    print("=" * 60)

    ready, rows = load_workspace(args.workspace_id)

    print("Ready documents:", len(ready))
    print("Ready chunks:", len(rows))

    sparse_audit(args.workspace_id, ready, rows)

    relevance_audit(rows)

    print("\n[SUCCESS] Diagnostic completed.")
    print("No database rows, vectors or configuration changed.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("[FAIL] Exception type:", type(exc).__name__)
        sys.exit(1)
