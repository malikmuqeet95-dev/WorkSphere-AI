"""Release boundary and adversarial tests; no real credentials or network."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.api.v1.http_security import SecureRoute
from app.core.auth_config import AuthSettings
from app.core.auth_rate_limit import RateLimited, RateUnavailable, consume
from app.ingestion import service
from app.security.resource_limits import enforce_resource
from app.services import workspace as workspace_service


@pytest.fixture
def auth():
    return AuthSettings(auth_jwt_secret="s" * 80, _env_file=None)


class MemoryRate:
    def __init__(self):
        self.count = {}
        self.fail = False

    def eval(self, script, number, key, seconds):
        if self.fail:
            raise RedisConnectionError("synthetic")
        self.count[key] = self.count.get(key, 0) + 1
        return self.count[key], seconds


def test_resource_budget_aggregates_across_workspace_and_routes(auth):
    rate, actor = MemoryRate(), uuid4()
    paths = (
        "/api/v1/workspaces/{wid}/search",
        "/api/v1/workspaces/{wid}/agent-runs",
        "/api/v1/workspaces/{wid}/conversations/{cid}/messages/stream",
    )
    for i in range(50):
        enforce_resource(rate, auth, actor, "POST", paths[i % 3])
    with pytest.raises(RateLimited):
        enforce_resource(rate, auth, actor, "POST", paths[0])
    enforce_resource(rate, auth, uuid4(), "POST", paths[0])
    assert len(rate.count) == 2 and all(str(actor) not in k for k in rate.count)


@pytest.mark.parametrize(
    "method,route,limit",
    [
        ("POST", "/workspaces", 10),
        ("POST", "/workspaces/{wid}/documents", 20),
        ("GET", "/workspaces/{wid}/documents/{did}/download", 30),
        ("POST", "/workspaces/{wid}/documents/{did}/retry", 10),
        ("DELETE", "/workspaces/{wid}/documents/{did}", 15),
        ("POST", "/workspaces/{wid}/members", 20),
    ],
)
def test_each_resource_limit(auth, method, route, limit):
    rate, actor = MemoryRate(), uuid4()
    for _ in range(limit):
        enforce_resource(rate, auth, actor, method, route)
    with pytest.raises(RateLimited):
        enforce_resource(rate, auth, actor, method, route)


def test_rate_outage_fail_closed_read_rule(auth):
    rate = MemoryRate()
    rate.fail = True
    with pytest.raises(RateUnavailable):
        enforce_resource(
            rate, auth, uuid4(), "GET", "/workspaces/{wid}/documents/{did}/download"
        )
    # Non-budgeted read does not contact Redis.
    enforce_resource(rate, auth, uuid4(), "GET", "/workspaces/{wid}")


@pytest.mark.parametrize("reply", [(None, 1), (1, -1), (0, 1), ("3", 1), (1,)])
def test_bad_redis_reply_fails_closed(reply):
    with pytest.raises(RateUnavailable):
        consume(
            SimpleNamespace(eval=lambda *a: reply), "synthetic", maximum=3, seconds=60
        )


def test_safe_headers_and_sanitized_failure(caplog):
    from fastapi import APIRouter

    router = APIRouter(route_class=SecureRoute)

    @router.get("/items/{item}")
    def fail(item: str):
        raise RuntimeError("fake-secret " + item)

    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        response = client.get("/items/private-value?token=fake-token")
    assert response.status_code == 500
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "fake-secret" not in response.text
    assert "private-value" not in caplog.text
    assert "fake-token" not in caplog.text


@pytest.mark.parametrize("mutation", ["revoked", "deleting", "changed", "none"])
def test_download_revalidates_after_io(monkeypatch, mutation):
    from contextlib import nullcontext

    doc = SimpleNamespace(
        filename="a.txt",
        storage_key="opaque",
        size_bytes=3,
        sha256="a" * 64,
        status="READY",
    )
    actor, wid, did = uuid4(), uuid4(), uuid4()
    db = SimpleNamespace(begin=nullcontext)
    checks = []

    def access(*args, **kw):
        checks.append(kw)
        if len(checks) > 1 and mutation == "revoked":
            raise workspace_service.NotFound("revoked")

    def read(*args, **kw):
        if mutation == "deleting":
            doc.status = "DELETING"
        elif mutation == "changed":
            doc.sha256 = "b" * 64
        return b"abc"

    monkeypatch.setattr(workspace_service, "access", access)
    monkeypatch.setattr(workspace_service, "require_document", lambda *a: doc)
    monkeypatch.setattr(service, "ObjectStore", lambda: SimpleNamespace(get=read))
    if mutation == "none":
        assert service.download(db, actor, wid, did) == ("a.txt", b"abc")
    else:
        with pytest.raises(workspace_service.NotFound):
            service.download(db, actor, wid, did)
    assert checks[-1].get("lock") is True
