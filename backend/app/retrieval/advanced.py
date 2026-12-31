"""Optional local decomposition and evidence diversification. No provider calls."""

import re
from itertools import zip_longest
from time import monotonic

from app.retrieval.context import requests_credential_disclosure
from app.services import retrieval


def rewrite(question, previous):
    if previous and re.search(
        r"\b(it|they|those|that|its|them|this|their|what about|how about)\b",
        question,
        re.I,
    ):
        if not requests_credential_disclosure(previous):
            return (
                (previous[:320] + " " + question) if len(question) < 400 else question
            )
    return question


def queries(question):
    parts = re.split(
        r"\s+(?:versus|vs\.?|and|compared (?:with|to))\s+|[?;]\s*", question, flags=re.I
    )
    return list(
        dict.fromkeys(
            [question] + [part.strip() for part in parts if len(part.strip()) > 3]
        )
    )[:3]


def diverse(items, limit):
    seen = set()
    first = []
    rest = []
    for p in items:
        (rest if p.document_id in seen else first).append(p)
        seen.add(p.document_id)
    return [
        p.model_copy(update={"rank": i})
        for i, p in enumerate((first + rest)[:limit], 1)
    ]


def expand(db, actor, wid, request, *, index, encoder):
    started = monotonic()
    # Selected files get a dedicated search each, bounded to five scopes.
    variants = (
        [(request.query, [did]) for did in dict.fromkeys(request.document_ids)]
        if len(request.document_ids) > 1
        else [(q, request.document_ids) for q in queries(request.query)]
    )
    results = [
        retrieval.search(
            db,
            actor,
            wid,
            request.model_copy(
                update={"advanced": False, "query": query, "document_ids": ids}
            ),
            index=index,
            encoder=encoder,
        )
        for query, ids in variants
    ]
    unique = {}
    for group in zip_longest(*(r.items for r in results)):
        for item in group:
            if item:
                unique.setdefault(item.chunk_id, item)
    items = diverse(unique.values(), request.limit)
    from app.services import grounded
    from app.services import workspace as workspace_service

    with db.begin():
        workspace_service.access(db, actor, wid, lock=True)
        if not grounded.still_current(db, wid, items):
            raise workspace_service.Conflict()
        if len(items) < request.limit and items:
            items.extend(siblings(db, wid, items, request.limit - len(items)))
    return results[0].model_copy(
        update={
            "items": items,
            "count": len(items),
            "latency_ms": round((monotonic() - started) * 1000),
        }
    )


def siblings(db, wid, items, remaining):
    """At most one adjacent sibling per seed in a verified layout section."""
    from sqlalchemy import select

    from app.ingestion.embeddings import EMBEDDING_VERSION
    from app.models.entities import DocumentChunk

    added = []
    used = {p.chunk_id for p in items}
    for seed in items[:3]:
        rows = db.scalars(
            select(DocumentChunk)
            .where(
                DocumentChunk.document_id == seed.document_id,
                DocumentChunk.workspace_id == wid,
                DocumentChunk.index_generation == seed.index_generation,
                DocumentChunk.embedding_version == EMBEDDING_VERSION,
                DocumentChunk.chunk_index.in_([seed.chunk_index, seed.chunk_index + 1]),
            )
            .order_by(DocumentChunk.chunk_index)
        ).all()
        if len(rows) != 2:
            continue
        first, other = rows
        parent = first.metadata_.get("parent")
        if (
            parent is None
            or parent != other.metadata_.get("parent")
            or other.id in used
        ):
            continue
        added.append(
            seed.model_copy(
                update={
                    "chunk_id": other.id,
                    "chunk_index": other.chunk_index,
                    "text": other.content,
                    "source_locator": other.source_locator,
                    "rank": len(items) + len(added) + 1,
                    "score": 0.0,
                    "dense_rank": None,
                    "sparse_rank": None,
                    "dense_score": None,
                    "sparse_score": None,
                }
            )
        )
        used.add(other.id)
        if len(added) == remaining:
            break
    return added
