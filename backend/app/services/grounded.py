"""Local retrieval and reranking before the provider is called."""

from sqlalchemy import and_, select

from app.ingestion.embeddings import EMBEDDING_VERSION
from app.models.entities import Document, DocumentChunk
from app.retrieval.context import build_search_context
from app.retrieval.rerank import rerank
from app.schemas.rag import SearchRequest
from app.services import retrieval


def prepare(db, actor, wid, question, *, document_ids=(), advanced=False, previous=""):
    from app.retrieval.advanced import rewrite
    from app.retrieval.context import Grounding

    query = rewrite(question, previous) if advanced else question
    found = retrieval.search(
        db,
        actor,
        wid,
        SearchRequest(
            query=query,
            mode="hybrid",
            limit=20,
            document_ids=list(document_ids),
            advanced=advanced or len(document_ids) > 1,
        ),
    )
    context = build_search_context(question, rerank(query, found.items))
    if document_ids and set(document_ids) != {p.document_id for p in context.sources}:
        return Grounding(None, ())
    return context


def still_current(db, wid, sources):
    """Called inside a transaction with workspace lock; compare snapshot to SQL."""
    if not sources:
        return True
    rows = db.execute(
        select(DocumentChunk, Document.filename)
        .join(
            Document,
            and_(
                Document.workspace_id == DocumentChunk.workspace_id,
                Document.id == DocumentChunk.document_id,
            ),
        )
        .where(
            DocumentChunk.workspace_id == wid,
            Document.workspace_id == wid,
            Document.is_current.is_(True),
            Document.status == "READY",
            DocumentChunk.index_generation == Document.index_generation,
            DocumentChunk.embedding_version == EMBEDDING_VERSION,
            DocumentChunk.id.in_([p.chunk_id for p in sources]),
        )
    ).all()
    current = {c.id: (c, name) for c, name in rows}
    for p in sources:
        if p.chunk_id not in current:
            return False
        c, name = current[p.chunk_id]
        if (
            c.document_id != p.document_id
            or c.chunk_index != p.chunk_index
            or c.index_generation != p.index_generation
            or c.content != p.text
            or c.source_locator != p.source_locator
            or name != p.filename
        ):
            return False
    return True
