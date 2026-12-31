"""Extension checks use isolated PostgreSQL and the existing HTTP fixtures."""

import os
import unicodedata
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pymupdf
import pytest
from sqlalchemy.orm import Session
from test_api_postgres import BASE, register_login, workspace

from app.models.entities import (
    AgentRun,
    Conversation,
    Invitation,
    Message,
    MessageCitation,
)
from app.services import workspace as workspace_service
from app.services.exports import render

pytest_plugins = ["test_api_postgres"]
live = pytest.mark.skipif(
    os.getenv("WORKSPHERE_RUN_DB_TESTS") != "1", reason="PostgreSQL opt-in"
)


def test_inert_export():
    title = "Team <script>alert(1)</script>"
    blocks = [("Summary", "A [source](javascript:bad)\n\n# not a heading")]
    assert b"    # not a heading" in render(title, blocks, "md")
    with pymupdf.open(stream=render(title, blocks, "pdf"), filetype="pdf") as pdf:
        assert "Team" in pdf[0].get_text()
        assert not pdf[0].get_links()


@live
def test_roles_invites(client, engine):
    owner, a = register_login(client, "Admin")
    user, b = register_login(client, "New")
    _, other = register_login(client, "Other")
    wid = workspace(client, a)
    path = f"{BASE}/workspaces/{wid}"
    invite = path + "/invitations"
    data = {"email": user["email"], "role": "VIEWER"}
    assert client.get(BASE + "/overview", headers=a).json()["spaces"][0]["id"] == wid
    assert (
        client.get(BASE + "/overview", params={"wid": wid}, headers=b).status_code
        == 404
    )
    for suffix in ("/team", "/feedback", "/reports", "/approvals", "/audit"):
        assert client.get(path + suffix, headers=b).status_code == 404
    assert (
        client.patch(
            path + "/members/" + owner["id"], headers=a, json={"role": "EDITOR"}
        ).status_code
        == 409
    )
    for case in ("expired", "revoked", "valid"):
        response = client.post(invite, headers=a, json=data)
        assert response.status_code == 201, response.text
        token = {"token": response.json()["token"]}
        team = client.get(path + "/team", headers=a).json()
        assert token["token"] not in str(team)
        iid = team["pending"][0]["id"]
        if case == "expired":
            with Session(engine) as db, db.begin():
                db.get(Invitation, UUID(iid)).expires_at = datetime.now(
                    UTC
                ) - timedelta(days=1)
        if case == "revoked":
            assert client.delete(invite + "/" + iid, headers=a).status_code == 200
        accept = BASE + "/invitations/accept"
        assert client.post(accept, headers=other, json=token).status_code == 404
        assert client.post(accept, headers=b, json=token).status_code == (
            200 if case == "valid" else 404
        )
        assert client.post(accept, headers=b, json=token).status_code == 404
    assert client.get(path + "/team", headers=b).json()["members"][0]["email"] is None
    assert client.post(invite, headers=b, json=data).status_code == 403
    assert client.get(path + "/feedback", headers=b).status_code == 403
    member = path + "/members/" + user["id"]
    assert client.patch(member, headers=b, json={"role": "ADMIN"}).status_code == 403
    with Session(engine) as db, db.begin():
        for capability in ("workflow", "edit"):
            with pytest.raises(workspace_service.Forbidden):
                workspace_service.access(
                    db, UUID(user["id"]), UUID(wid), **{capability: True}
                )
    assert client.patch(member, headers=a, json={"role": "EDITOR"}).status_code == 200
    with Session(engine) as db, db.begin():
        workspace_service.access(
            db, UUID(user["id"]), UUID(wid), edit=True, workflow=True
        )
    assert client.delete(member, headers=a).status_code == 204
    assert client.get(path + "/team", headers=b).status_code == 404


@live
def test_feedback_export_analytics(client, engine):
    owner, a = register_login(client, "Reviewer")
    _, b = register_login(client, "Other")
    wid = UUID(workspace(client, a, "Operations"))
    path = f"{BASE}/workspaces/{wid}"
    cid, mid, rid, sid = uuid4(), uuid4(), uuid4(), uuid4()
    with Session(engine) as db, db.begin():
        uid = UUID(owner["id"])
        db.add(
            Conversation(id=cid, workspace_id=wid, user_id=uid, title="Travel policy")
        )
        db.flush()
        db.add(
            Message(
                id=mid,
                conversation_id=cid,
                workspace_id=wid,
                client_request_id=uuid4(),
                role="ASSISTANT",
                content="Insufficient evidence for this request.",
                status="COMPLETED",
            )
        )
        db.add(
            AgentRun(
                id=rid,
                workspace_id=wid,
                user_id=uid,
                workflow_type="knowledge_assistant",
                input_payload={},
                state_payload={},
                output_payload={
                    "tool": "generate_report",
                    "result": {
                        "title": "Launch review",
                        "executive_summary": {
                            "text": "The release is scheduled for Friday."
                        },
                        "findings": [{"text": "Two items remain."}],
                        "recommendations": [{"text": "Review testing."}],
                        "sources": [],
                    },
                },
                status="COMPLETED",
                idempotency_key=str(uuid4()),
            )
        )
        db.add(
            AgentRun(
                id=sid,
                workspace_id=wid,
                user_id=uid,
                workflow_type="knowledge_assistant",
                input_payload={},
                state_payload={},
                output_payload={
                    "tool": "summarize_document",
                    "result": {"summary": "Review on Friday.", "sources": []},
                },
                status="COMPLETED",
                idempotency_key=str(uuid4()),
            )
        )
        workspace_service.audit(db, uid, wid, "RAG_TURN_RESERVED", "message", mid)
    url = path + "/messages/" + str(mid) + "/feedback"
    assert client.post(url, headers=b, json={"rating": "UP"}).status_code == 404
    for rating in ("UP", "DOWN"):
        response = client.post(
            url,
            headers=a,
            json={
                "rating": rating,
                "category": "Missing information",
                "correction": "Check the handbook",
            },
        )
        assert response.status_code == 200, response.text
    ratings = client.get(path + "/feedback", headers=a).json()
    assert len(ratings) == 1 and ratings[0]["rating"] == "DOWN"
    review = path + "/feedback/" + ratings[0]["id"]
    assert (
        client.patch(review, headers=a, json={"review": "CANDIDATE"}).status_code == 200
    )
    stats = BASE + f"/analytics?wid={wid}&start=2020-01-01&end=2029-12-31"
    assert client.get(stats, headers=b).status_code == 404
    result = client.get(stats, headers=a)
    assert result.status_code == 200, result.text
    assert result.json()["Feedback"][0]["review"] == "CANDIDATE"
    assert "handbook" not in result.text
    assert {r["id"] for r in client.get(path + "/reports", headers=a).json()} == {
        str(rid),
        str(sid),
    }
    events = client.get(path + "/audit", headers=a).json()
    assert any(e["action"] == "FEEDBACK_CANDIDATE" for e in events)
    assert "handbook" not in str(events)
    for kind, item, expected in [
        ("answer", mid, "Insufficient evidence"),
        ("conversation", cid, "Travel policy"),
        ("report", rid, "Two items remain."),
        ("report", sid, "Review on Friday."),
    ]:
        for fmt in ("md", "pdf"):
            file = path + f"/exports/{kind}/{item}?fmt={fmt}"
            assert client.get(file, headers=b).status_code == 404
            response = client.get(file, headers=a)
            assert response.status_code == 200, response.text[:200]
            if fmt == "pdf":
                with pymupdf.open(stream=response.content, filetype="pdf") as pdf:
                    assert expected in unicodedata.normalize("NFKC", pdf[0].get_text())
            else:
                assert expected in response.text
            if os.getenv("WS_SAMPLE_DIR"):
                sample = "summary" if item == sid else kind
                (Path(os.environ["WS_SAMPLE_DIR"]) / f"{sample}.{fmt}").write_bytes(
                    response.content
                )
    with Session(engine) as db, db.begin():
        db.add(
            MessageCitation(
                workspace_id=wid,
                message_id=mid,
                citation_index=0,
                source_label="S1",
                source_locator={},
                is_valid=False,
            )
        )
    assert (
        client.get(path + f"/exports/conversation/{cid}?fmt=md", headers=a).status_code
        == 409
    )


@pytest.mark.parametrize("ext", ["txt", "csv", "pdf", "docx"])
def test_inert_previews(monkeypatch, ext):
    import io

    from docx import Document

    from app.api.v1.endpoints import files
    from app.ingestion import service

    content = b'<script>test</script>,"value, with comma"'
    if ext == "pdf":
        content = render("Policy", [("Test", "Text")], "pdf")
    if ext == "docx":
        doc = Document()
        doc.add_paragraph("Policy text")
        stream = io.BytesIO()
        doc.save(stream)
        content = stream.getvalue()
    monkeypatch.setattr(service, "download", lambda *args: ("policy." + ext, content))
    result = files.preview(uuid4(), uuid4(), None, uuid4())
    assert result["pages"] == 1
    if ext == "pdf":
        assert result["png"].startswith("iVBOR")
    elif ext == "csv":
        assert result["rows"][0][1] == "value, with comma"
    else:
        assert "text" in result


@live
def test_migration_roundtrip(monkeypatch):
    from sqlalchemy import text

    from app.db.migration_support import (
        project_engine,
        run_revision,
        temporary_database,
        verify_schema,
    )

    with temporary_database(project_engine()) as db:
        from app.db import migration_support

        run_revision(db, "upgrade", "0001_phase4")
        with monkeypatch.context() as patch:
            # Disposable database has a random name instead of "worksphere".
            patch.setattr(migration_support, "require_local_dev", lambda engine: None)
            assert migration_support.preflight(db) == "legacy"
        uid, wid = uuid4(), uuid4()
        with db.begin() as conn:
            args = dict(uid=uid, wid=wid)
            conn.execute(
                text("""INSERT INTO users(id,email,password_hash,full_name)
            VALUES(:uid,'legacy@example.org','test','Alex')"""),
                args,
            )
            conn.execute(
                text("""INSERT INTO workspaces(id,name,created_by)
            VALUES(:wid,'Team',:uid)"""),
                args,
            )
            conn.execute(
                text("""INSERT INTO workspace_members(id,user_id,workspace_id)
            VALUES(gen_random_uuid(),:uid,:wid)"""),
                args,
            )
        run_revision(db, "upgrade", "head")
        verify_schema(db)
        with db.connect() as conn:
            assert conn.execute(
                text("SELECT role,legacy_limits FROM workspace_members")
            ).one() == ("EDITOR", True)
        run_revision(db, "downgrade", "0001_phase4")
        with db.connect() as conn:
            assert conn.scalar(text("SELECT role FROM workspace_members")) == "MEMBER"
        run_revision(db, "upgrade", "head")
        verify_schema(db)
