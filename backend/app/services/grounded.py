"""Local retrieval and reranking before the provider is called."""

from sqlalchemy import and_, select

from app.ingestion.embeddings import EMBEDDING_VERSION
from app.models.entities import Document, DocumentChunk
from app.retrieval.context import build_search_context
from app.retrieval.rerank import rerank
from app.schemas.phase9 import SearchRequest
from app.services import retrieval


def prepare(db, actor, wid, question):
    found = retrieval.search(
        db, actor, wid, SearchRequest(query=question, mode="hybrid", limit=20)
    )
    return build_search_context(question, rerank(question, found.items))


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
