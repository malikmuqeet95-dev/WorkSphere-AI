"""Knowledge search and single-document summarization. No business writes."""

from copy import deepcopy

from sqlalchemy import func, select

from app.agents.contracts import (
    DocumentSummaryResult,
    KnowledgeSearchResult,
    SearchHit,
)
from app.agents.evidence import recheck, refs, usage
from app.ingestion.embeddings import EMBEDDING_VERSION
from app.llm.structured import generate_structured
from app.models.entities import Document, DocumentChunk
from app.retrieval.context import (
    ABSTAIN,
    MAX_SOURCES,
    build_context,
    evidence_prefix,
    labels,
    validate_grounded,
)
from app.retrieval.rerank import MAX_PASSAGE_CHARS, Reranked
from app.schemas.rag import Passage, SearchRequest
from app.services import retrieval
from app.services import workspace as workspace_service


def search_knowledge(factory, scope, args):
    with factory() as db:
        found = retrieval.search(
            db, scope.actor_id, scope.workspace_id, SearchRequest(**args.model_dump())
        )
    recheck(factory, scope, found.items)
    return KnowledgeSearchResult(
        mode=found.mode,
        score_kind=found.score_kind,
        latency_ms=found.latency_ms,
        items=tuple(
            SearchHit(
                rank=p.rank,
                score=p.score,
                document_id=p.document_id,
                chunk_id=p.chunk_id,
                index_generation=p.index_generation,
                filename=p.filename,
                source_locator=p.source_locator,
                text=p.text[:MAX_PASSAGE_CHARS],
            )
            for p in found.items
        ),
    )


def document_snapshot(factory, scope, document_id):
    """First bounded current chunks; never claim that a partial sample is complete."""
    with factory() as db, db.begin():
        workspace_service.access(db, scope.actor_id, scope.workspace_id, lock=True)
        doc = db.scalar(
            select(Document).where(
                Document.workspace_id == scope.workspace_id,
                Document.id == document_id,
                Document.is_current.is_(True),
                Document.status == "READY",
            )
        )
        if doc is None:
            raise workspace_service.NotFound("Ready document not found")
        filters = (
            DocumentChunk.workspace_id == scope.workspace_id,
            DocumentChunk.document_id == doc.id,
            DocumentChunk.index_generation == doc.index_generation,
        )
        total = db.scalar(
            select(func.count()).select_from(DocumentChunk).where(*filters)
        )
        rows = db.scalars(
            select(DocumentChunk)
            .where(
                *filters,
                DocumentChunk.embedding_version == EMBEDDING_VERSION,
            )
            .order_by(DocumentChunk.chunk_index)
            .limit(MAX_SOURCES)
        ).all()
        passages = tuple(
            Passage(
                chunk_id=c.id,
                document_id=c.document_id,
                filename=doc.filename,
                chunk_index=c.chunk_index,
                index_generation=c.index_generation,
                source_locator=deepcopy(c.source_locator),
                text=c.content,
                rank=i,
                score=1.0,
            )
            for i, c in enumerate(rows, 1)
            if c.content.strip() and c.source_locator
        )
        return total, passages


def summarize_document(factory, scope, args, provider_settings):
    total, passages = document_snapshot(factory, scope, args.document_id)
    # The positive value is a selection marker, not a model relevance score.
    grounding = build_context(
        "Summarize the selected document passages concisely. Focus: "
        + args.focus
        + " . Do not claim coverage of unprovided content.",
        [Reranked(p, 1.0) for p in passages],
    )
    recheck(factory, scope, grounding.sources)
    meta = None
    if grounding.request is None:
        content, bound = ABSTAIN, ()
    else:
        settings = provider_settings()
        result = generate_structured(
            settings, grounding.request, allowed_labels=labels(grounding)
        )
        content, bound = validate_grounded(result.answer, grounding)
        meta = usage(result.generation)
        recheck(factory, scope, grounding.sources)
    count = len(grounding.sources)
    return DocumentSummaryResult(
        status="COMPLETED" if bound else "INSUFFICIENT_EVIDENCE",
        document_id=args.document_id,
        summary=content,
        sources=refs(bound),
        total_chunks=total,
        selected_chunks=count,
        complete_document=(
            total > 0
            and count == total
            and all(
                len(p.text) <= MAX_PASSAGE_CHARS
                and evidence_prefix(p.text) == p.text.strip()
                for p in grounding.sources
            )
        ),
        usage=meta,
    )
