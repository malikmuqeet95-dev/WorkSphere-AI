"""Evaluate the authorized local search and grounded generation pipeline."""

from time import monotonic
from uuid import UUID

from sqlalchemy import select

from app.evaluation.dataset import digest
from app.evaluation.observability import usage_record
from app.ingestion.chunking import normalize
from app.ingestion.embeddings import EMBEDDING_VERSION
from app.llm.structured import generate_structured
from app.models.entities import Document, DocumentChunk, LLMUsageEvent
from app.retrieval.context import (
    ABSTAIN,
    build_search_context,
    labels,
    validate_grounded,
)
from app.retrieval.rerank import rerank
from app.schemas.rag import SearchRequest
from app.services import grounded, retrieval
from app.services import workspace as workspace_service


class ScopeInvalid(Exception):
    """No results or content may escape an invalid or changed evaluation scope."""


class SyntheticScope:
    def __init__(self, factory, actor, manifest, corpus):
        self.factory = factory
        self.actor = actor
        self.wid = UUID(manifest["workspace_id"])
        self.ids = {name: UUID(id_) for name, id_ in manifest["documents"].items()}
        self.corpus = corpus
        if set(self.ids) != set(corpus) or len(set(self.ids.values())) != len(corpus):
            raise ScopeInvalid("Unexpected manifest")

    def verify(self, passages=()):
        with self.factory() as db, db.begin():
            ws = workspace_service.access(
                db, self.actor, self.wid, admin=True, lock=True
            )
            if not ws.name.startswith("Phase 11 Eval "):
                raise ScopeInvalid("Not a dedicated evaluation workspace")
            documents = db.scalars(
                select(Document).where(Document.workspace_id == self.wid)
            ).all()
            if len(documents) != len(self.corpus):
                raise ScopeInvalid("Unexpected document count")
            generations = {}
            for d in documents:
                if (
                    d.filename not in self.ids
                    or d.id != self.ids[d.filename]
                    or d.sha256 != digest(self.corpus[d.filename])
                    or d.status != "READY"
                ):
                    raise ScopeInvalid("Unexpected document identity or state")
                generations[d.id] = d.index_generation
            chunks = db.scalars(
                select(DocumentChunk).where(DocumentChunk.workspace_id == self.wid)
            ).all()
            if len(chunks) != len(self.corpus):
                raise ScopeInvalid("Fixture must have exactly one chunk per file")
            expected = {
                id_: normalize(self.corpus[name].decode())
                for name, id_ in self.ids.items()
            }
            if {c.document_id for c in chunks} != set(expected):
                raise ScopeInvalid("Unexpected chunk identities")
            for c in chunks:
                if (
                    c.chunk_index != 0
                    or c.index_generation != generations[c.document_id]
                    or c.embedding_version != EMBEDDING_VERSION
                    or normalize(c.content) != expected[c.document_id]
                ):
                    raise ScopeInvalid("Unexpected indexed content or generation")
            if not grounded.still_current(db, self.wid, passages):
                raise ScopeInvalid("Stale passages")
            for p in passages:
                if (
                    self.ids.get(p.filename) != p.document_id
                    or normalize(p.text) != expected[p.document_id]
                ):
                    raise ScopeInvalid("Unexpected passage content")

    def retrieve(self, question, mode):
        self.verify()
        start = monotonic()
        with self.factory() as db:
            result = retrieval.search(
                db,
                self.actor,
                self.wid,
                SearchRequest(
                    query=question,
                    mode="hybrid" if mode == "hybrid_rerank" else mode,
                    limit=20,
                ),
            )
        rank = rerank(question, result.items) if mode == "hybrid_rerank" else None
        ordered = [r.passage for r in rank] if rank is not None else result.items
        elapsed = (monotonic() - start) * 1000
        self.verify(ordered)
        return ordered, rank, elapsed

    def answer(self, question, settings, prices, trace, case):
        start = monotonic()
        with trace.span("phase11-answer-retrieval", case) as obs:
            ordered, rank, elapsed = self.retrieve(question, "hybrid_rerank")
            trace.update(
                obs, meta={"hits": len(ordered), "latency_ms": round(elapsed, 2)}
            )
        grounding = build_search_context(question, rank)
        self.verify(grounding.sources)
        rec = None
        if grounding.request is None:
            content, bound = ABSTAIN, ()
        else:
            with trace.span(
                "phase11-grounded-generation", case, model=settings.selected_model
            ) as obs:
                result = generate_structured(
                    settings, grounding.request, allowed_labels=labels(grounding)
                )
                from app.agents.evidence import usage

                rec = usage_record(usage(result.generation), prices)
                trace.update(
                    obs, meta={"provider": rec["provider"], "case": case}, usage=rec
                )
                content, bound = validate_grounded(result.answer, grounding)
            self.verify(grounding.sources)
        return (
            content,
            [
                {
                    "label": label,
                    "filename": p.filename,
                    "text": p.text,
                    "locator": p.source_locator,
                }
                for label, p in bound
            ],
            rec,
            (monotonic() - start) * 1000,
        )

    def persisted_usage(self, prices):
        self.verify()
        with self.factory() as db, db.begin():
            workspace_service.access(db, self.actor, self.wid, admin=True, lock=True)
            rows = db.scalars(
                select(LLMUsageEvent)
                .where(LLMUsageEvent.workspace_id == self.wid)
                .order_by(LLMUsageEvent.created_at.desc())
                .limit(1001)
            ).all()
            truncated = len(rows) > 1000
            return {
                "truncated_at_1000": truncated,
                "rows": [
                    {
                        **usage_record(r, prices),
                        "operation": r.operation,
                        "persisted_cost_usd": str(r.estimated_cost_usd)
                        if r.estimated_cost_usd is not None
                        else None,
                    }
                    for r in rows[:1000]
                ],
            }
