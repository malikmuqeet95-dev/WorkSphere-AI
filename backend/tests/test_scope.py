from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.evaluation import integration
from app.evaluation.dataset import digest


def fixture(monkeypatch):
    docid, wid, actor = uuid4(), uuid4(), uuid4()
    corpus = {"sample.txt": b"Friday.\n"}
    doc = SimpleNamespace(
        filename="sample.txt",
        id=docid,
        sha256=digest(corpus["sample.txt"]),
        status="READY",
        index_generation=1,
    )
    chunk = SimpleNamespace(
        document_id=docid,
        chunk_index=0,
        index_generation=1,
        embedding_version=integration.EMBEDDING_VERSION,
        content="Friday.",
    )
    ws = SimpleNamespace(name="Phase 11 Eval synthetic")
    monkeypatch.setattr(integration.workspace_service, "access", lambda *a, **kw: ws)
    monkeypatch.setattr(integration.grounded, "still_current", lambda *a: True)

    class Session:
        def __init__(self):
            self.output = [[doc], [chunk]]

        def begin(self):
            return nullcontext()

        def scalars(self, query):
            return SimpleNamespace(all=lambda: self.output.pop(0))

    scope = integration.SyntheticScope(
        lambda: nullcontext(Session()),
        actor,
        {"workspace_id": str(wid), "documents": {"sample.txt": str(docid)}},
        corpus,
    )
    return scope, ws, doc, chunk


def test_exact_scope(monkeypatch):
    scope, _, _, _ = fixture(monkeypatch)
    scope.verify()


@pytest.mark.parametrize(
    "field,value",
    [
        ("status", "PENDING"),
        ("filename", "other.txt"),
        ("sha256", "fake"),
        ("index_generation", 2),
        ("id", uuid4()),
    ],
)
def test_wrong_document_never_accepted(monkeypatch, field, value):
    scope, _, doc, _ = fixture(monkeypatch)
    setattr(doc, field, value)
    with pytest.raises(integration.ScopeInvalid):
        scope.verify()


def test_wrong_workspace_name(monkeypatch):
    scope, ws, _, _ = fixture(monkeypatch)
    ws.name = "Production"
    with pytest.raises(integration.ScopeInvalid):
        scope.verify()


def test_unknown_index_content(monkeypatch):
    scope, _, _, chunk = fixture(monkeypatch)
    chunk.content = "not approved"
    with pytest.raises(integration.ScopeInvalid):
        scope.verify()


def test_stale_passage(monkeypatch):
    scope, _, _, _ = fixture(monkeypatch)
    monkeypatch.setattr(integration.grounded, "still_current", lambda *a: False)
    with pytest.raises(integration.ScopeInvalid):
        scope.verify()
