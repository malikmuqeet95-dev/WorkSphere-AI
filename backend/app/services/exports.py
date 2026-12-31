"""Create inert exports from a saved snapshot after checking every cited source."""

import json
from datetime import UTC, datetime
from html import escape
from io import BytesIO

import pymupdf
from sqlalchemy import case, select

from app.agents.workflows import sources_current
from app.models.entities import AgentRun, Message
from app.services import chat
from app.services import workspace as workspace_service


def snapshot(db, actor, wid, kind, item):
    with db.begin():
        workspace = workspace_service.access(db, actor, wid, lock=True)
        blocks = [
            ("Workspace", workspace.name),
            ("Generated", datetime.now(UTC).isoformat()),
        ]
        if kind == "report":
            run = db.scalar(
                select(AgentRun).where(
                    AgentRun.workspace_id == wid,
                    AgentRun.user_id == actor,
                    AgentRun.id == item,
                    AgentRun.status == "COMPLETED",
                )
            )
            if (
                not run
                or not run.output_payload
                or run.output_payload.get("tool")
                not in ("generate_report", "summarize_document")
            ):
                raise workspace_service.NotFound()
            if not sources_current(db, wid, run.output_payload):
                raise workspace_service.Conflict()
            result = run.output_payload["result"]
            title = result.get("title", "Document summary")
            blocks.append(("Saved", run.updated_at.isoformat()))
            if result.get("status") == "INSUFFICIENT_EVIDENCE":
                blocks.append(("Notice", "Insufficient evidence"))
            if "summary" in result:
                blocks.append(("Summary", result["summary"]))
            for key in ("executive_summary", "findings", "recommendations"):
                sections = result.get(key, [])
                for section in sections if isinstance(sections, list) else [sections]:
                    labels = " ".join(
                        "[" + label + "]" for label in section.get("source_labels", [])
                    )
                    blocks.append(
                        (key.replace("_", " ").title(), section["text"] + " " + labels)
                    )
            for src in result.get("sources", []):
                blocks.append(
                    (
                        "Source " + src["source_label"],
                        src["filename"] + " " + json.dumps(src["source_locator"]),
                    )
                )
        else:
            query = select(Message).where(Message.workspace_id == wid)
            cid = item
            if kind == "answer":
                query = query.where(
                    Message.id == item,
                    Message.role == "ASSISTANT",
                    Message.status == "COMPLETED",
                )
                message = db.scalar(query)
                if not message:
                    raise workspace_service.NotFound()
                cid = message.conversation_id
            convo = chat.owned(db, actor, wid, cid, lock=True)
            title = convo.title
            messages = db.scalars(
                query.where(Message.conversation_id == cid).order_by(
                    Message.created_at,
                    case((Message.role == "USER", 0), else_=1),
                    Message.id,
                )
            ).all()
            sources = chat.citation_views(db, wid, [m.id for m in messages])
            for message in messages:
                if message.status == "STREAMING":
                    raise workspace_service.Conflict()
                citations = sources.get(message.id, [])
                if any(not c.is_valid for c in citations):
                    raise workspace_service.Conflict()
                blocks.append(
                    (
                        message.role + " " + message.created_at.isoformat(),
                        message.content
                        if message.status == "COMPLETED"
                        else "Response failed",
                    )
                )
                for c in citations:
                    blocks.append(
                        (
                            "Source " + c.source_label,
                            c.filename + " " + json.dumps(c.source_locator),
                        )
                    )
        return title, blocks


def render(title, blocks, fmt):
    if fmt == "md":
        # Indented literal blocks keep embedded HTML, links and fences inert.
        def literal(value):
            return "\n".join("    " + line for line in value.splitlines())

        return (
            "# WorkSphere AI\n\n"
            + literal(title)
            + "\n\n"
            + "\n\n".join(
                "## " + label + "\n\n" + literal(value) for label, value in blocks
            )
        ).encode()
    html = (
        "<h1>"
        + escape(title)
        + "</h1>"
        + "".join(
            "<h3>" + escape(k) + "</h3><p>" + escape(v).replace("\n", "<br/>") + "</p>"
            for k, v in blocks
        )
    )
    story = pymupdf.Story(
        html=html,
        user_css="body{font-size:11pt;color:#182036} h3{color:#4338ca}",
    )
    stream = BytesIO()
    writer = pymupdf.DocumentWriter(stream)
    for _ in range(1000):
        device = writer.begin_page(pymupdf.paper_rect("a4"))
        more, _ = story.place(pymupdf.Rect(44, 40, 551, 800))
        story.draw(device)
        writer.end_page()
        if not more:
            break
    else:
        raise workspace_service.Conflict("Export too large")
    writer.close()
    return stream.getvalue()
