"""Scoped Qdrant reads and defensive hit parsing."""

import logging
import math
from dataclasses import dataclass
from uuid import UUID

from qdrant_client import models

from app.ingestion.embeddings import DIMENSION, EMBEDDING_VERSION, ModelUnavailable
from app.ingestion.vectors import DENSE, SPARSE, IndexUnavailable

logger = logging.getLogger(__name__)

MAX_QUERY_TOKENS = 256
MAX_READY_DOCS = 500
MAX_CANDIDATES = 60


class QueryTooLong(ValueError):
    pass


class SearchScopeTooLarge(ValueError):
    pass


@dataclass(frozen=True)
class Candidate:
    chunk_id: UUID
    document_id: UUID
    generation: int
    chunk_index: int
    score: float


def check_token_budget(encoder, query: str) -> None:
    try:
        count = len(encoder.tokenizer.encode(query, add_special_tokens=False).ids)
    except Exception:
        raise ModelUnavailable("Query tokenization unavailable") from None
    if count > MAX_QUERY_TOKENS:
        raise QueryTooLong("Query exceeds the retrieval token limit")


def exact(key, value):
    return models.FieldCondition(key=key, match=models.MatchValue(value=value))


def scope_filter(wid: UUID, ready: dict[UUID, int]) -> models.Filter:
    if not ready or len(ready) > MAX_READY_DOCS:
        raise ValueError("Invalid retrieval scope")
    # Match exact (document, generation) pairs, never separate independent lists.
    pairs = [
        models.Filter(
            must=[exact("document_id", str(did)), exact("index_generation", gen)]
        )
        for did, gen in sorted(ready.items(), key=lambda item: str(item[0]))
    ]
    return models.Filter(
        must=[
            exact("workspace_id", str(wid)),
            exact("embedding_version", EMBEDDING_VERSION),
            models.Filter(should=pairs),
        ]
    )


def check_index(index) -> None:
    """Read-only schema guard. Never call ingestion ensure() from search."""
    try:
        p = index.client.get_collection(index.collection).config.params
        if (
            not isinstance(p.vectors, dict)
            or set(p.vectors) != {DENSE}
            or p.vectors[DENSE].size != DIMENSION
            or p.vectors[DENSE].distance != models.Distance.COSINE
            or not p.sparse_vectors
            or set(p.sparse_vectors) != {SPARSE}
            or p.sparse_vectors[SPARSE].modifier != models.Modifier.IDF
        ):
            raise ValueError
    except Exception:
        raise IndexUnavailable("Search index unavailable or incompatible") from None


def parse_hit(point, wid: UUID, ready: dict[UUID, int]) -> Candidate | None:
    try:
        p = point.payload
        if (
            not isinstance(p, dict)
            or p.get("workspace_id") != str(wid)
            or p.get("embedding_version") != EMBEDDING_VERSION
        ):
            return None
        cid = UUID(str(point.id))
        did = UUID(p["document_id"])
        gen, pos = p["index_generation"], p["chunk_index"]
        if (
            p.get("chunk_id") != str(cid)
            or type(gen) is not int
            or type(pos) is not int
            or pos < 0
            or ready.get(did) != gen
            or not math.isfinite(point.score)
        ):
            return None
        return Candidate(cid, did, gen, pos, float(point.score))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def sparse_overlap(point, query: models.SparseVector) -> bool:
    """A signed score is a ranking value, not proof of a matching term."""
    try:
        stored = point.vector[SPARSE]
        if (
            not isinstance(stored, models.SparseVector)
            or len(stored.indices) != len(stored.values)
            or len(set(stored.indices)) != len(stored.indices)
            or any(not math.isfinite(v) or v <= 0 for v in stored.values)
        ):
            return False
        return not set(query.indices).isdisjoint(stored.indices)
    except (TypeError, KeyError, AttributeError, ValueError):
        return False


def query_points(index, wid, ready, vector, using, limit):
    if not ready:
        return []
    if not 1 <= limit <= MAX_CANDIDATES or using not in {DENSE, SPARSE}:
        raise ValueError("Invalid candidate query")
    scope = scope_filter(wid, ready)
    try:
        response = index.client.query_points(
            collection_name=index.collection,
            query=vector,
            using=using,
            query_filter=scope,
            limit=limit,
            with_payload=[
                "workspace_id",
                "document_id",
                "chunk_id",
                "chunk_index",
                "index_generation",
                "embedding_version",
            ],
            with_vectors=[SPARSE] if using == SPARSE else False,
            timeout=10,
        )
        hits = []
        for point in response.points[:limit]:
            hit = parse_hit(point, wid, ready)
            if hit is not None and (using != SPARSE or sparse_overlap(point, vector)):
                hits.append(hit)
        if using == SPARSE and any(hit.score <= 0 for hit in hits):
            # Preserve the server's raw ranking rather than fabricating positive BM25.
            # Investigate server IDF statistics separately before production deployment.
            logger.warning("Sparse search returned verified nonpositive scores")
        # Stable order even on score ties. Duplicates can never increase rank.
        hits.sort(key=lambda h: (-h.score, str(h.chunk_id)))
        found = set()
        unique = []
        for hit in hits:
            if hit.chunk_id not in found:
                unique.append(hit)
                found.add(hit.chunk_id)
        return unique
    except Exception:
        raise IndexUnavailable("Scoped vector query unavailable") from None
