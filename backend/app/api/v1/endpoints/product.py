"""User-scoped product read models. No prompts, trace identifiers or payloads."""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import text

from app.api.v1.http_security import Actor, Db, SecureRoute
from app.services import workspace as workspace_service

router = APIRouter(tags=["product"], route_class=SecureRoute)


def rows(db, sql, params):
    return [dict(r) for r in db.execute(text(sql), params).mappings()]


@router.get("/overview")
def overview(
    db: Db, actor: Actor, wid: UUID | None = None, q: str = Query("", max_length=100)
):
    with db.begin():
        workspace_service.actor(db, actor)
        if wid:
            workspace_service.access(db, actor, wid)

        def fetch(sql):
            scope = """WITH scope AS (SELECT w.id,w.name,w.description,
            m.role,m.legacy_limits
            FROM workspaces w JOIN workspace_members m ON m.workspace_id=w.id
            WHERE m.user_id=:uid AND (CAST(:wid AS uuid) IS NULL OR w.id=:wid)) """
            return rows(db, scope + sql, dict(uid=actor, wid=wid, q=q.lower()))

        spaces = fetch("SELECT * FROM scope ORDER BY name,id")
        counts = fetch("""SELECT
        (SELECT count(*) FROM conversations c JOIN scope s ON c.workspace_id=s.id
        WHERE c.user_id=:uid) conversations,
        (SELECT count(*) FROM workspace_members m JOIN scope s ON
        m.workspace_id=s.id) members,
        (SELECT count(*) FROM agent_approvals a JOIN scope s ON a.workspace_id=s.id
        JOIN agent_runs r ON r.id=a.agent_run_id WHERE a.status='PENDING'
        AND a.expires_at>now() AND (s.role='ADMIN' OR r.user_id=:uid)) approvals""")[0]
        docs = fetch("""SELECT d.status,count(*) n FROM documents d JOIN scope s
        ON s.id=d.workspace_id WHERE d.is_current GROUP BY d.status""")
        runs = fetch("""SELECT r.status,count(*) n FROM agent_runs r JOIN scope s
        ON s.id=r.workspace_id WHERE r.user_id=:uid GROUP BY r.status""")
        recent = {}
        for key, table, label, condition in [
            (
                "documents",
                "documents",
                "t.filename",
                "t.is_current AND t.status <> 'DELETING'",
            ),
            ("chat", "conversations", "t.title", "t.user_id=:uid"),
            (
                "workflows",
                "agent_runs",
                "coalesce(t.input_payload->>'operation','Workflow')",
                "t.user_id=:uid",
            ),
            (
                "audit",
                "audit_logs",
                "t.action",
                "(s.role='ADMIN' OR t.actor_user_id=:uid)",
            ),
        ]:
            status = "t.status" if key in {"documents", "workflows"} else "NULL"
            recent[key] = fetch(f"""SELECT t.id,t.workspace_id,s.name,{label} title,
            {status} status,t.created_at FROM {table} t JOIN scope s ON
        s.id=t.workspace_id
            WHERE {condition} AND strpos(lower({label}),:q)>0
            ORDER BY t.created_at DESC,t.id LIMIT 20""")
        return dict(spaces=spaces, counts=counts, docs=docs, runs=runs, recent=recent)


@router.get("/analytics")
def analytics(db: Db, actor: Actor, start: date, end: date, wid: UUID | None = None):
    """UTC inclusive dates, limited to administered workspaces."""
    if start > end or (end - start).days > 3660:
        raise workspace_service.Conflict("Invalid date interval")
    with db.begin():
        workspace_service.actor(db, actor)
        if wid:
            workspace_service.access(db, actor, wid, admin=True)

        def metric(table, columns, extra=""):
            return rows(
                db,
                f"""SELECT {columns} FROM {table} t
            JOIN workspace_members m ON m.workspace_id=t.workspace_id
            WHERE m.user_id=:uid AND m.role='ADMIN'
            AND (CAST(:wid AS uuid) IS NULL OR t.workspace_id=:wid)
            AND t.created_at >= (CAST(:start AS date)::timestamp AT TIME ZONE 'UTC')
            AND t.created_at < ((CAST(:end AS date)+1)::timestamp AT TIME ZONE 'UTC')
            {extra}""",
                dict(uid=actor, wid=wid, start=start, end=end),
            )

        def latency(column):
            return f"""round(avg({column})::numeric,1) mean_ms,
            percentile_cont(.5) within group(order by {column}) p50_ms,
            percentile_cont(.95) within group(order by {column}) p95_ms"""

        studio = {}
        if db.scalar(text("SELECT to_regclass('public.automations') IS NOT NULL")):
            studio["Automation studio"] = metric(
                "automations",
                """count(*) runs,
            round(avg((t.status='COMPLETED')::int),3) completion_rate,
            round(avg((t.status='FAILED')::int),3) failure_rate,
            round(avg(((t.data->>'attempt')::int>1)::int),3) retry_rate,
            sum((t.data->'metrics'->>'calls')::int) tool_calls,
            avg((t.data->'metrics'->>'ms')::int)::int graph_ms,
            round(sum((t.data->'metrics'->>'matched')::int)::numeric/
            nullif(sum((t.data->'metrics'->>'steps')::int),0),3) route_match,
            sum((t.data->'usage'->>'input_tokens')::int) input_tokens,
            sum((t.data->'usage'->>'output_tokens')::int) output_tokens,
            CASE WHEN count(t.data->'usage'->>'estimated_cost_usd')=
            count(t.data->'usage'->>'input_tokens') THEN
            sum((t.data->'usage'->>'estimated_cost_usd')::numeric) END cost_usd
            """,
                "AND t.kind='run'",
            )
            studio["Studio decisions"] = metric(
                "audit_logs",
                "t.action,count(*) total",
                """AND t.action IN ('STUDIO_APPROVED','STUDIO_REJECTED',
            'STUDIO_EXPIRED','STUDIO_UNCERTAIN') GROUP BY t.action""",
            )
        return {
            **studio,
            "Documents": metric(
                "documents",
                "t.status,count(*) total",
                "AND t.is_current GROUP BY t.status",
            ),
            "Conversations": metric("conversations", "count(*) total"),
            "Feedback": metric(
                "feedback",
                "t.rating,t.category,t.review,count(*) total",
                "GROUP BY t.rating,t.category,t.review",
            ),
            "Questions": metric("messages", "count(*) total", "AND t.role='USER'"),
            "Executions": metric(
                "agent_runs", "t.status,count(*) total", "GROUP BY t.status"
            ),
            "Approvals": metric(
                "agent_approvals", "t.status,count(*) total", "GROUP BY t.status"
            ),
            "Generation": metric(
                "llm_usage_events",
                """t.provider,t.model,t.operation,count(*) calls,
            count(t.trace_id) traced_calls,
            CASE WHEN count(t.input_tokens)=count(*) THEN sum(t.input_tokens)
        END input_tokens,
            CASE WHEN count(t.output_tokens)=count(*) THEN
        sum(t.output_tokens) END output_tokens,
            CASE WHEN count(t.estimated_cost_usd)=count(*) THEN
        sum(t.estimated_cost_usd) END cost_usd,
            """
                + latency("t.latency_ms"),
                "GROUP BY t.provider,t.model,t.operation",
            ),
            "Retrieval": metric(
                "audit_logs",
                "t.metadata->>'cache' cache,count(*) searches,"
                + latency("(t.metadata->>'latency_ms')::numeric"),
                "AND t.action='RETRIEVAL_MEASURED' GROUP BY 1",
            ),
        }


@router.get("/workspaces/{wid}/documents/{did}/inspect")
def inspect_document(
    wid: UUID, did: UUID, db: Db, actor: Actor, offset: int = Query(0, ge=0)
):
    with db.begin():
        workspace_service.access(db, actor, wid, lock=True)
        doc = workspace_service.require_document(db, wid, did)
        if doc.status == "DELETING":
            raise workspace_service.NotFound()
        params = dict(
            wid=wid,
            did=did,
            series=doc.series_id,
            offset=offset,
            generation=doc.index_generation,
        )
        versions = rows(
            db,
            """SELECT d.id,d.version,d.filename,d.created_at,d.is_current,d.status,
        d.size_bytes,d.mime_type,d.index_generation,u.full_name uploader,
        (SELECT count(*) FROM document_chunks c WHERE c.workspace_id=d.workspace_id
        AND c.document_id=d.id AND c.index_generation=d.index_generation) chunks,
        (SELECT j.error_code FROM ingestion_jobs j WHERE j.workspace_id=d.workspace_id
        AND j.document_id=d.id ORDER BY j.created_at DESC LIMIT 1) failure
        FROM documents d JOIN users u ON u.id=d.uploaded_by
        WHERE d.workspace_id=:wid AND d.series_id=:series AND d.status!='DELETING'
        ORDER BY d.version DESC""",
            params,
        )
        chunks = (
            rows(
                db,
                """SELECT id,chunk_index,content,source_locator,token_count,
        index_generation,embedding_version,
        metadata->>'chunking_version' AS chunking_version,
        metadata->>'section' AS section
        FROM document_chunks WHERE workspace_id=:wid
        AND document_id=:did AND index_generation=:generation ORDER BY chunk_index
        LIMIT 20 OFFSET :offset""",
                params,
            )
            if doc.status == "READY"
            else []
        )
        return dict(versions=versions, chunks=chunks)


@router.get("/workspaces/{wid}/audit")
def history(wid: UUID, actor: Actor, db: Db, offset: int = Query(0, ge=0)):
    """Admins see workspace events. Other members see their own actions."""
    with db.begin():
        workspace_service.access(db, actor, wid)
        return rows(
            db,
            """SELECT a.id,a.created_at,a.action,a.resource_type,
            a.resource_id,u.full_name AS actor FROM audit_logs a
            JOIN workspace_members m ON m.workspace_id=a.workspace_id
            LEFT JOIN users u ON u.id=a.actor_user_id
            WHERE a.workspace_id=:wid AND m.user_id=:uid
            AND (m.role='ADMIN' OR a.actor_user_id=:uid)
            ORDER BY a.created_at DESC,a.id DESC LIMIT 21 OFFSET :offset""",
            dict(wid=wid, uid=actor, offset=offset),
        )


@router.get("/workspaces/{wid}/sources")
def source_choices(wid: UUID, actor: Actor, db: Db):
    """Ready versions for comparison and current documents for scoped chat."""
    with db.begin():
        workspace_service.access(db, actor, wid)
        return rows(
            db,
            """SELECT id,filename,version,is_current,series_id FROM documents
            WHERE workspace_id=:wid AND status='READY'
            ORDER BY is_current DESC,filename,version DESC LIMIT 500""",
            dict(wid=wid),
        )
