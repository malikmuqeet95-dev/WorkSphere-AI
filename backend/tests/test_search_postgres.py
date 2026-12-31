"""Real PostgreSQL/HTTP, embedded Qdrant, deterministic query embeddings."""

from functools import partial
from uuid import UUID, uuid4

import pytest
from phase9_fixtures import fake_encoder, memory_index, point
from sqlalchemy import delete, update
from sqlalchemy.orm import Session
from test_api_postgres import (
    BASE,
    add_member,
    client,
    engine,
    pytestmark,
    register_login,
    workspace,
)

from app.api.v1.endpoints.search import get_searcher
from app.ingestion.embeddings import EMBEDDING_VERSION
from app.ingestion.vectors import IndexUnavailable
from app.main import app
from app.models.entities import Document, DocumentChunk, WorkspaceMember
from app.services import retrieval

# Imported fixtures and DB opt-in marker.
assert client and engine and pytestmark


@pytest.fixture
def corpus(client, engine):
    owner, admin = register_login(client, "Owner")
    member, member_auth = register_login(client, "Member")
    _, outsider = register_login(client, "Outsider")
    wid = UUID(workspace(client, admin))
    add_member(client, admin, str(wid), member)
    other = UUID(workspace(client, outsider))
    index = memory_index()

    def insert(w, status="READY", generation=2, version=EMBEDDING_VERSION):
        did, cid = uuid4(), uuid4()
        with Session(engine) as db, db.begin():
            db.add(
                Document(
                    id=did,
                    workspace_id=w,
                    uploaded_by=UUID(owner["id"]),
                    filename="policy.txt",
                    mime_type="text/plain",
                    size_bytes=10,
                    storage_key=str(did),
                    sha256=did.hex * 2,
                    status=status,
                    index_generation=generation,
                )
            )
            db.flush()
            db.add(
                DocumentChunk(
                    id=cid,
                    workspace_id=w,
                    document_id=did,
                    chunk_index=0,
                    content=f"policy {cid}",
                    token_count=2,
                    source_locator={"line_start": 1, "line_end": 1},
                    index_generation=generation,
                    embedding_version=version,
                )
            )
        point(index, w, did, generation, cid=cid)
        return did, cid

    did, cid = insert(wid)
    _, foreign = insert(other)
    insert(wid, status="FAILED")
    insert(wid, status="DELETING")
    insert(wid, version="old")
    point(index, wid, did, 1)
    point(index, wid, did, 2)  # orphan vector
    # Forged vector metadata referencing a foreign relational chunk.
    point(index, wid, did, 2, cid=foreign)
    app.dependency_overrides[get_searcher] = lambda: partial(
        retrieval.search, index=index, encoder=fake_encoder()
    )
    try:
        yield wid, did, cid, admin, member_auth, outsider, member, index, other
    finally:
        app.dependency_overrides.pop(get_searcher, None)
        index.client.close()


def call(client, wid, headers, **kw):
    return client.post(
        f"{BASE}/workspaces/{wid}/search",
        headers=headers,
        json={"query": "policy", **kw},
    )


@pytest.mark.parametrize("mode", ["dense", "sparse", "hybrid"])
def test_authorized_search_and_untrusted_points(client, corpus, mode):
    wid, _, cid, admin, member, *_ = corpus
    for auth in (admin, member):
        r = call(client, wid, auth, mode=mode)
        assert r.status_code == 200, r.text
        assert r.headers["cache-control"] == "no-store"
        body = r.json()
        assert body["mode"] == mode
        assert body["count"] == 1
        assert body["items"][0]["chunk_id"] == str(cid)
        assert body["items"][0]["text"] == f"policy {cid}"
        assert body["items"][0]["rank"] == 1


def test_unauthorized_and_bad_request(client, corpus):
    wid, _, _, admin, _, outsider, *_ = corpus
    assert call(client, wid, {}).status_code == 401
    assert call(client, wid, outsider).status_code == 404
    assert call(client, wid, admin, limit=21).status_code == 422


def test_empty_scope_avoids_inference(client, corpus, monkeypatch):
    wid, _, _, admin, *_ = corpus
    empty = workspace(client, admin, "Empty")
    monkeypatch.setattr(
        retrieval, "check_index", lambda *_: pytest.fail("unexpected index read")
    )
    r = call(client, empty, admin)
    assert r.status_code == 200 and r.json()["items"] == []


def test_revoked_during_retrieval(client, corpus, engine, monkeypatch):
    wid, _, _, _, member_auth, _, member, *_ = corpus
    actual = retrieval.retrieve_dense

    def revoke(*args):
        hits = actual(*args)
        with engine.begin() as conn:
            conn.execute(
                delete(WorkspaceMember).where(
                    WorkspaceMember.workspace_id == wid,
                    WorkspaceMember.user_id == UUID(member["id"]),
                )
            )
        return hits

    monkeypatch.setattr(retrieval, "retrieve_dense", revoke)
    assert call(client, wid, member_auth).status_code == 404


def test_generation_changed_during_retrieval(client, corpus, engine, monkeypatch):
    wid, did, _, admin, *_ = corpus
    actual = retrieval.retrieve_dense

    def change(*args):
        hits = actual(*args)
        with engine.begin() as conn:
            conn.execute(
                update(Document).where(Document.id == did).values(index_generation=3)
            )
        return hits

    monkeypatch.setattr(retrieval, "retrieve_dense", change)
    r = call(client, wid, admin)
    assert r.status_code == 200 and r.json()["count"] == 0


def test_index_failure_sanitized(client, corpus, monkeypatch):
    wid, _, _, admin, *_ = corpus

    def fail(*args):
        raise IndexUnavailable("private connection data")

    monkeypatch.setattr(retrieval, "check_index", fail)
    r = call(client, wid, admin)
    assert r.status_code == 503 and "private connection data" not in r.text


def test_rate_limit(client, corpus):
    wid, _, _, admin, *_ = corpus
    for _ in range(30):
        assert call(client, wid, admin).status_code == 200
    assert call(client, wid, admin).status_code == 429


def test_scoped_queries(client, corpus):
    wid, did, cid, admin, member, outsider, *_ = corpus
    for auth in [admin, member]:
        resp = call(client, wid, auth, advanced=True, document_ids=[str(did)])
        assert resp.status_code == 200, resp.text
        assert [item["chunk_id"] for item in resp.json()["items"]] == [str(cid)]
        assert not call(client, wid, auth, file_type="pdf").json()["items"]
        assert call(client, wid, auth, document_ids=[str(uuid4())]).status_code == 404
    assert call(client, wid, outsider, advanced=True).status_code == 404


def test_comparison(client, corpus, engine):
    wid, did, _, admin, _, outsider, *_ = corpus
    second = uuid4()
    with Session(engine) as db, db.begin():
        first = db.get(Document, did)
        db.add(
            Document(
                id=second,
                workspace_id=wid,
                uploaded_by=first.uploaded_by,
                filename="new.txt",
                mime_type="text/plain",
                size_bytes=10,
                storage_key=str(second),
                sha256=second.hex * 2,
                status="READY",
                index_generation=1,
            )
        )
        db.flush()
        db.add(
            DocumentChunk(
                workspace_id=wid,
                document_id=second,
                chunk_index=0,
                content="Allowance: 450",
                token_count=2,
                source_locator={"page": 1},
                index_generation=1,
                embedding_version=EMBEDDING_VERSION,
            )
        )
    url = f"{BASE}/workspaces/{wid}/comparison?left={did}&right={second}"
    assert client.get(url, headers=outsider).status_code == 404
    assert client.get(url, headers=admin).json()["added"][0]["text"] == "Allowance: 450"
    assert "Allowance: 450" in client.get(url + "&fmt=md", headers=admin).text
    assert client.get(url + "&fmt=pdf", headers=admin).content.startswith(b"%PDF")
