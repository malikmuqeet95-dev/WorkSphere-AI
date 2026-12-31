"""Compare bounded indexed text, retaining version-specific source references."""

import re
from datetime import UTC, datetime

from sqlalchemy import select

from app.models.entities import DocumentChunk
from app.services import workspace as workspace_service


def statements(chunks):
    output = {}
    for chunk in chunks:
        for line in re.split(r"\n+|(?<=[.!?])\s+", chunk.content):
            line = " ".join(line.split())
            if not line:
                continue
            if len(output) >= 1000:
                raise workspace_service.Conflict("Comparison limit")
            output.setdefault(
                line,
                {"text": line, "chunk": str(chunk.id), "locator": chunk.source_locator},
            )
    return output


def key(text):
    head, sep, _ = text.partition(":")
    if sep and head.strip() and len(head) < 100:
        return head.casefold()
    normalized = re.sub(r"\b\d+(?:[.,]\d+)?\b", "#", text.casefold())
    return normalized if "#" in normalized else None


def differences(left, right):
    common = left.keys() & right.keys()
    removed = {s: v for s, v in left.items() if s not in common}
    added = {s: v for s, v in right.items() if s not in common}
    matches = {}
    for s in added:
        matches.setdefault(key(s), []).append(s)
    conflicts = []
    for s in removed:
        match = matches.get(key(s), [])
        if key(s) and len(match) == 1:
            conflicts.append([removed[s], added[match[0]]])
    return {
        "shared": [[left[s], right[s]] for s in sorted(common)],
        "removed": list(removed.values()),
        "added": list(added.values()),
        "possible_conflicts": conflicts,
    }


def compare(db, actor, wid, left, right):
    if left == right:
        raise workspace_service.Conflict()
    with db.begin():
        workspace = workspace_service.access(db, actor, wid, lock=True)

        def snapshot(did):
            doc = workspace_service.require_document(db, wid, did)
            if doc.status != "READY":
                raise workspace_service.Conflict()
            chunks = db.scalars(
                select(DocumentChunk)
                .where(
                    DocumentChunk.workspace_id == wid,
                    DocumentChunk.document_id == did,
                    DocumentChunk.index_generation == doc.index_generation,
                )
                .order_by(DocumentChunk.chunk_index)
                .limit(101)
            ).all()
            if len(chunks) > 100:
                raise workspace_service.Conflict("Comparison limit")
            return {
                "id": str(did),
                "filename": doc.filename,
                "version": doc.version,
                "generation": doc.index_generation,
            }, statements(chunks)

        a, x = snapshot(left)
        b, y = snapshot(right)
        return {
            "workspace": workspace.name,
            "sources": [a, b],
            "missing": not x or not y,
            **(differences(x, y) if x and y else {}),
        }


def blocks(result):
    sections = [
        ("Workspace", result["workspace"]),
        ("Generated", datetime.now(UTC).isoformat()),
        (
            "Method",
            "Exact indexed text. Possible conflicts match numeric patterns "
            "or field labels. Verify against both originals.",
        ),
    ]
    for label, source in zip(["A", "B"], result["sources"], strict=True):
        sections.append(
            (
                "Source " + label,
                f"{source['filename']} v{source['version']} "
                f"· {source['id']} · generation {source['generation']}",
            )
        )
    if result["missing"]:
        sections.append(
            ("Missing evidence", "At least one document has no indexed evidence.")
        )
    else:
        for group in ("shared", "removed", "added", "possible_conflicts"):
            lines = []
            for item in result[group]:
                pairs = (
                    zip("AB", item, strict=True)
                    if isinstance(item, list)
                    else [("B" if group == "added" else "A", item)]
                )
                for label, ref in pairs:
                    lines.append(
                        f"[{label} · {ref['chunk']} · {ref['locator']}] {ref['text']}"
                    )
            sections.append(
                (group.replace("_", " ").title(), "\n".join(lines) or "None detected")
            )
    return sections
