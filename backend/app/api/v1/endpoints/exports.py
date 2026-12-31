from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Response

from app.api.v1.endpoints.product import rows
from app.api.v1.http_security import Actor, Db, SecureRoute
from app.services import workspace as workspace_service
from app.services.exports import render, snapshot

router = APIRouter(
    prefix="/workspaces/{wid}", tags=["exports"], route_class=SecureRoute
)


@router.get("/reports")
def reports(wid: UUID, db: Db, actor: Actor):
    with db.begin():
        workspace_service.access(db, actor, wid)
        return rows(
            db,
            """SELECT id,updated_at,output_payload->>'tool' kind
        FROM agent_runs WHERE workspace_id=:wid AND user_id=:actor AND
        status='COMPLETED'
        AND output_payload->>'tool' IN ('generate_report','summarize_document')
        ORDER BY updated_at DESC""",
            dict(wid=wid, actor=actor),
        )


@router.get(
    "/exports/{kind}/{item}",
    response_class=Response,
    responses={
        200: {
            "content": {
                "application/octet-stream": {
                    "schema": {"type": "string", "format": "binary"}
                }
            }
        }
    },
)
def export(
    wid: UUID,
    kind: Literal["answer", "conversation", "report"],
    item: UUID,
    fmt: Literal["md", "pdf"],
    db: Db,
    actor: Actor,
):
    title, blocks = snapshot(db, actor, wid, kind, item)
    return Response(
        render(title, blocks, fmt),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{kind}-{item}.{fmt}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.get("/comparison")
def compare_documents(
    wid: UUID,
    left: UUID,
    right: UUID,
    actor: Actor,
    db: Db,
    fmt: Literal["md", "pdf"] | None = None,
):
    from app.services.comparison import blocks, compare

    result = compare(db, actor, wid, left, right)
    if not fmt:
        return result
    return Response(
        render("Indexed text comparison", blocks(result), fmt),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="comparison-{left}.{fmt}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
