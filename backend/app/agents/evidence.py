"""Read-only, scoped evidence snapshots and mandatory freshness checks."""

from app.agents.contracts import AgentError, InferenceMeta, SourceRef
from app.services import grounded
from app.services import workspace as workspace_service


def recheck(factory, scope, passages):
    with factory() as db, db.begin():
        workspace_service.access(db, scope.actor_id, scope.workspace_id, lock=True)
        if not grounded.still_current(db, scope.workspace_id, passages):
            raise AgentError("AGENT_STALE_EVIDENCE")


def refs(bound):
    return tuple(
        SourceRef(
            source_label=label,
            document_id=p.document_id,
            chunk_id=p.chunk_id,
            index_generation=p.index_generation,
            filename=p.filename,
            source_locator=p.source_locator,
        )
        for label, p in bound
    )


def usage(result):
    return InferenceMeta(
        request_id=result.request_id,
        provider=result.provider,
        model=result.model,
        input_tokens=result.usage.input_tokens,
        output_tokens=result.usage.output_tokens,
        latency_ms=result.latency_ms,
    )
