"""Read-only search orchestration: authorize, retrieve, revalidate, rank."""

from contextlib import suppress
from copy import deepcopy
from dataclasses import dataclass
from time import monotonic
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.ingestion.embeddings import EMBEDDING_VERSION, get_encoder
from app.ingestion.vectors import IndexUnavailable, VectorIndex
from app.models.entities import AuditLog, Document, DocumentChunk
from app.retrieval.common import (
    MAX_CANDIDATES,
    MAX_READY_DOCS,
    SearchScopeTooLarge,
    check_index,
)
from app.retrieval.dense import retrieve_dense
from app.retrieval.fusion import fuse
from app.retrieval.sparse import retrieve_sparse
from app.schemas.rag import Passage, SearchRequest, SearchResponse
from app.security.search_cache import open_cache
from app.services import workspace as workspace_service


@dataclass(frozen=True)
class VerifiedChunk:
    document_id: UUID
    filename: str
    chunk_index: int
    index_generation: int
    source_locator: dict
    content: str


def ready_scope(db: Session, actor: UUID, wid: UUID, document_ids=(), file_type=None):
    with db.begin():
        workspace_service.access(db, actor, wid)
        rows = db.execute(
            select(Document.id, Document.index_generation)
            .where(
                Document.workspace_id == wid,
                Document.id.in_(document_ids) if document_ids else True,
                Document.filename.ilike("%." + file_type) if file_type else True,
                Document.is_current.is_(True),
                Document.status == "READY",
            )
            .order_by(Document.id)
            .limit(MAX_READY_DOCS + 1)
        ).all()
        if len(rows) > MAX_READY_DOCS:
            raise SearchScopeTooLarge("Too many ready documents for bounded MVP search")
        scope = dict(rows)
        if document_ids and not file_type and set(document_ids) != scope.keys():
            raise workspace_service.NotFound()
        return scope


def authorized_rows(db, actor, wid, dense, sparse):
    # No vector-store text or metadata is trusted for display or prompt content.
    ids = {h.chunk_id for h in dense + sparse}
    with db.begin():
        # Short workspace lock coordinates with membership and lifecycle mutations.
        # No inference or network calls while holding this lock.
        workspace_service.access(db, actor, wid, lock=True)
        rows = (
            db.execute(
                select(DocumentChunk, Document.filename)
                .join(
                    Document,
                    and_(
                        Document.id == DocumentChunk.document_id,
                        Document.workspace_id == DocumentChunk.workspace_id,
                    ),
                )
                .where(
                    DocumentChunk.id.in_(ids),
                    Document.workspace_id == wid,
                    DocumentChunk.workspace_id == wid,
                    Document.is_current.is_(True),
                    Document.status == "READY",
                    Document.index_generation == DocumentChunk.index_generation,
                    DocumentChunk.embedding_version == EMBEDDING_VERSION,
                )
            ).all()
            if ids
            else []
        )
        verified = {c.id: (c, filename) for c, filename in rows}

        def keep(hits):
            return [
                h
                for h in hits
                if h.chunk_id in verified
                and verified[h.chunk_id][0].document_id == h.document_id
                and verified[h.chunk_id][0].index_generation == h.generation
                and verified[h.chunk_id][0].chunk_index == h.chunk_index
                and verified[h.chunk_id][0].content.strip()
                and verified[h.chunk_id][0].source_locator
            ]

        dense, sparse = keep(dense), keep(sparse)
        snapshots = {
            h.chunk_id: VerifiedChunk(
                c.document_id,
                name,
                c.chunk_index,
                c.index_generation,
                deepcopy(c.source_locator),
                c.content,
            )
            for h in dense + sparse
            for c, name in [verified[h.chunk_id]]
        }
        return snapshots, dense, sparse


def search(
    db: Session,
    actor: UUID,
    wid: UUID,
    request: SearchRequest,
    *,
    index=None,
    encoder=None,
):
    started = monotonic()
    if request.advanced:
        from app.retrieval.advanced import expand

        return expand(db, actor, wid, request, index=index, encoder=encoder)
    scope = (
        ready_scope(db, actor, wid, request.document_ids, request.file_type)
        if request.document_ids or request.file_type
        else ready_scope(db, actor, wid)
    )
    dense, sparse = [], []
    # Injected test indexes/encoders never use the real cache.
    cache = (
        open_cache(actor, wid, scope, request)
        if index is None and encoder is None
        else None
    )
    cached = cache.get() if cache is not None else None
    if cached is not None:
        dense, sparse = cached
    elif scope:
        own_index = index is None
        if own_index:
            try:
                index = VectorIndex()
            except Exception:
                raise IndexUnavailable("Search index unavailable") from None
        try:
            check_index(index)
            encoder = encoder if encoder is not None else get_encoder()
            pool = min(MAX_CANDIDATES, max(20, request.limit * 3))
            if request.mode in {"dense", "hybrid"}:
                dense = retrieve_dense(index, wid, scope, request.query, pool, encoder)
            if request.mode in {"sparse", "hybrid"}:
                sparse = retrieve_sparse(
                    index, wid, scope, request.query, pool, encoder
                )
        finally:
            if own_index:
                with suppress(Exception):
                    index.client.close()
    # Store only raw scoped candidate IDs/numeric ranks, not passage content.
    if cached is None and cache is not None:
        cache.put(dense, sparse)
    # Snapshot text as DTOs inside a short authorized transaction. Revalidate
    # both rankings before RRF; stale hits cannot promote unauthorized evidence.
    rows, dense, sparse = authorized_rows(db, actor, wid, dense, sparse)
    ranked = fuse(dense, sparse, request.mode)[: request.limit]
    items = [
        Passage(
            chunk_id=hit.chunk_id,
            document_id=rows[hit.chunk_id].document_id,
            filename=rows[hit.chunk_id].filename,
            chunk_index=rows[hit.chunk_id].chunk_index,
            index_generation=rows[hit.chunk_id].index_generation,
            source_locator=rows[hit.chunk_id].source_locator,
            text=rows[hit.chunk_id].content,
            rank=rank,
            score=hit.score,
            dense_rank=hit.dense_rank,
            sparse_rank=hit.sparse_rank,
            dense_score=hit.dense_score,
            sparse_score=hit.sparse_score,
        )
        for rank, hit in enumerate(ranked, 1)
    ]
    elapsed = round((monotonic() - started) * 1000)
    if db is not None and (encoder is not None or cache is not None):
        with db.begin():
            workspace_service.access(db, actor, wid)
            db.add(
                AuditLog(
                    workspace_id=wid,
                    actor_user_id=actor,
                    action="RETRIEVAL_MEASURED",
                    resource_type="search",
                    metadata_={
                        "latency_ms": elapsed,
                        "cache": None
                        if cache is None
                        else ("hit" if cached is not None else "miss"),
                    },
                )
            )
    return SearchResponse(
        mode=request.mode,
        score_kind={"dense": "cosine", "sparse": "bm25", "hybrid": "rrf"}[request.mode],
        count=len(items),
        limit=request.limit,
        latency_ms=elapsed,
        items=items,
    )
