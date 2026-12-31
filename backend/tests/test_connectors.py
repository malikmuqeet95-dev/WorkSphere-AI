import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from test_api_postgres import BASE, register_login, workspace

from app.ingestion import connectors, dispatch, providers, service
from app.models.entities import Connector, Document, IngestionJob

pytest_plugins = ["test_api_postgres"]


@pytest.mark.skipif(
    os.getenv("WORKSPHERE_RUN_DB_TESTS") != "1", reason="Disposable PostgreSQL"
)
def test_connector(client, engine, monkeypatch):
    _, a = register_login(client, "Source")
    _, b = register_login(client, "Other")
    wid = workspace(client, a)
    url = BASE + "/workspaces/" + wid + "/connectors"
    factory = sessionmaker(engine)
    secret = "synthetic-credential"
    monkeypatch.setenv("WS_CONNECTOR_KEY", Fernet.generate_key().decode())
    payload = dict(
        provider="notion",
        remote_id=str(uuid4()),
        credential=secret,
        publish_to_workspace=True,
        scheduled=True,
    )
    assert client.post(url, headers=b, json=payload).status_code == 404
    response = client.post(url, headers=a, json=payload)
    assert response.status_code == 202, response.text
    assert secret not in response.text
    with factory() as db:
        assert secret not in db.scalar(select(Connector)).sealed
    item = url + "/" + response.json()["id"]

    class Storage:
        def put(self, *args):
            pass

    monkeypatch.setattr(service, "ObjectStore", Storage)
    monkeypatch.setattr(dispatch, "publish_job", lambda jid: None)
    monkeypatch.setattr(
        providers, "fetch", lambda *args: ("1", "guide.txt", b"Approved guide")
    )
    assert connectors.sync_one(factory)
    state = client.get(url, headers=a).json()[0]
    assert state["status"] == "SUBMITTED", state
    assert not connectors.sync_one(factory)
    with factory.begin() as db:
        doc = db.scalar(select(Document))
        doc.status = "READY"
        job = db.scalar(select(IngestionJob))
        job.status = "SUCCEEDED"
        job.finished_at = datetime.now(UTC)
    assert client.post(item + "/sync", headers=a).status_code == 202
    assert connectors.sync_one(factory)
    assert client.get(url, headers=a).json()[0]["status"] == "UNCHANGED"

    def revoked(*args):
        raise providers.SyncFailure("CHECK_ACCESS")

    monkeypatch.setattr(providers, "fetch", revoked)
    with factory.begin() as db:
        db.scalar(select(Connector)).next_run = datetime.now(UTC) - timedelta(seconds=1)
    assert connectors.sync_one(factory)
    state = client.get(url, headers=a).json()[0]
    assert state["status"] == "CHECK_ACCESS" and not state["scheduled"]
    monkeypatch.setattr(
        providers, "fetch", lambda *args: ("2", "guide.txt", b"Updated text")
    )
    assert client.post(item + "/sync", headers=a).status_code == 202
    assert connectors.sync_one(factory)
    state = client.get(url, headers=a).json()[0]
    assert state["status"] == "SUBMITTED" and state["revision"] == "2"
    with factory() as db:
        documents = db.scalars(select(Document).order_by(Document.version)).all()
        assert len(documents) == 2 and documents[0].series_id == documents[1].series_id
    assert client.delete(item, headers=b).status_code == 404
    assert client.delete(item, headers=a).status_code == 200
    assert client.get(url, headers=a).json() == []


def test_notion():
    uid = str(uuid4())

    def handler(req):
        assert req.url.host == "api.notion.com"
        if "/pages/" in req.url.path:
            return httpx.Response(200, json={"last_edited_time": "t"})
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "type": "paragraph",
                        "paragraph": {"rich_text": [{"plain_text": "Guide"}]},
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert providers.notion(client, "secret", uid, None)[2] == b"Guide"
        assert providers.notion(client, "secret", uid, "t") is None


def test_drive():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key

    key = (
        generate_private_key(65537, 2048)
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        .decode()
    )

    def handler(req):
        if req.method == "POST":
            assert req.url.host == "oauth2.googleapis.com"
            return httpx.Response(200, json={"access_token": "test"})
        assert req.url.host == "www.googleapis.com"
        if "alt" in req.url.params:
            return httpx.Response(200, content=b"Policy")
        return httpx.Response(
            200, json={"version": "2", "name": "Policy.txt", "mimeType": "text/plain"}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        credential = json.dumps(
            {"client_email": "test@example.org", "private_key": key}
        )
        assert providers.drive(client, credential, "file1", None) == (
            "2",
            "Policy.txt",
            b"Policy",
        )
        assert providers.drive(client, credential, "file1", "2") is None
