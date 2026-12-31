"""Real HTTP + disposable PostgreSQL. Only Redis is doubled in this module."""

import os
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.api.v1.http_security import get_api_db
from app.core.auth_config import AuthSettings, get_auth_settings
from app.core.auth_rate_limit import get_rate_redis
from app.core.http_auth_config import HttpAuthSettings, get_http_auth_settings
from app.db.migration_support import project_engine, run_revision, temporary_database
from app.models.entities import User
from app.schemas.workspace import DocumentRegistration
from app.services import workspace as workspace_service

HEADERS = {"Origin": "http://localhost:3000", "X-CSRF-Protection": "1"}
PASSWORD = "synthetic-not-real-password-123"


class MemoryRedis:
    def __init__(self):
        self.counts = {}

    def eval(self, script, number, key, seconds):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key], seconds


pytestmark = pytest.mark.skipif(
    os.getenv("WORKSPHERE_RUN_DB_TESTS") != "1",
    reason="Explicit local DB opt-in required",
)
BASE = "/api/v1"


@pytest.fixture(scope="module")
def engine():
    with temporary_database(project_engine()) as db:
        run_revision(db, "upgrade", "head")
        yield db


@pytest.fixture
def client(engine):
    from app.main import app

    def session():
        with Session(engine) as db:
            yield db

    cfg = AuthSettings(auth_jwt_secret="s" * 80, _env_file=None)
    http = HttpAuthSettings(auth_cookie_secure=False, _env_file=None)
    fake = MemoryRedis()
    original = app.dependency_overrides.copy()
    app.dependency_overrides.update(
        {
            get_api_db: session,
            get_auth_settings: lambda: cfg,
            get_http_auth_settings: lambda: http,
            get_rate_redis: lambda: fake,
        }
    )
    try:
        with TestClient(app, base_url="http://localhost:8000") as api:
            yield api
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)


def register_login(client, label):
    email = f"{label}-{uuid4().hex}@example.com"
    r = client.post(
        BASE + "/auth/register",
        headers=HEADERS,
        json={"email": email, "password": PASSWORD, "full_name": label},
    )
    assert r.status_code == 201, r.text
    profile = r.json()
    login = client.post(
        BASE + "/auth/login",
        headers=HEADERS,
        json={"email": email, "password": PASSWORD},
    )
    assert login.status_code == 200, login.text
    return profile, {"Authorization": "Bearer " + login.json()["access_token"]}


def workspace(client, headers, name="Workspace"):
    r = client.post(BASE + "/workspaces", headers=headers, json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def add_member(client, admin, wid, user):
    r = client.post(
        f"{BASE}/workspaces/{wid}/members",
        headers=admin,
        json={"email": user["email"], "role": "MEMBER"},
    )
    assert r.status_code == 201, r.text


def test_mounted_routes_and_cors(client):
    spec = client.get("/openapi.json").json()["paths"]
    for path in (
        "/auth/register",
        "/auth/login",
        "/auth/refresh",
        "/auth/logout",
        "/auth/me",
        "/workspaces",
        "/workspaces/{wid}",
        "/workspaces/{wid}/members",
        "/workspaces/{wid}/members/{uid}",
        "/workspaces/{wid}/documents",
        "/workspaces/{wid}/documents/{did}",
        "/workspaces/{wid}/documents/{did}/retry",
    ):
        assert BASE + path in spec
    preflight = client.options(
        BASE + "/auth/login",
        headers={
            "Origin": HEADERS["Origin"],
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-csrf-protection",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-credentials"] == "true"


def test_registration_duplicate_login_and_update(client):
    user, auth = register_login(client, "Owner")
    assert (
        client.post(
            BASE + "/auth/register",
            headers=HEADERS,
            json={
                "email": user["email"],
                "password": PASSWORD,
                "full_name": "Duplicate",
            },
        ).status_code
        == 409
    )
    assert (
        client.post(
            BASE + "/auth/login",
            headers=HEADERS,
            json={"email": user["email"], "password": "incorrect"},
        ).status_code
        == 401
    )
    assert client.get(BASE + "/auth/me", headers=auth).json()["id"] == user["id"]
    changed = client.patch(
        BASE + "/auth/me", headers=auth, json={"full_name": "Updated"}
    )
    assert changed.status_code == 200 and changed.json()["full_name"] == "Updated"
    assert (
        client.patch(
            BASE + "/auth/me", headers=auth, json={"is_active": False}
        ).status_code
        == 422
    )


def test_refresh_rotation_replay_and_logout(client):
    register_login(client, "Rotate")
    old = client.cookies.get("worksphere_refresh")
    rotated = client.post(BASE + "/auth/refresh", headers=HEADERS)
    assert rotated.status_code == 200
    new = client.cookies.get("worksphere_refresh")
    assert new != old and "refresh_token" not in rotated.json()
    # Explicit cookie on isolated request, avoiding the client cookie jar.
    client.cookies.clear()
    replay = client.post(
        BASE + "/auth/refresh",
        headers={**HEADERS, "Cookie": f"worksphere_refresh={old}"},
    )
    assert replay.status_code == 401
    assert (
        client.post(
            BASE + "/auth/refresh",
            headers={**HEADERS, "Cookie": f"worksphere_refresh={new}"},
        ).status_code
        == 401
    )
    _, _ = register_login(client, "Logout")
    latest = client.cookies.get("worksphere_refresh")
    r = client.post(BASE + "/auth/logout", headers=HEADERS)
    assert r.status_code == 204 and not r.content
    assert client.cookies.get("worksphere_refresh") is None
    assert (
        client.post(
            BASE + "/auth/refresh",
            headers={**HEADERS, "Cookie": f"worksphere_refresh={latest}"},
        ).status_code
        == 401
    )


def test_inactive_account_access_denied(client, engine):
    user, auth = register_login(client, "Inactive")
    with engine.begin() as conn:
        conn.execute(
            update(User).where(User.id == UUID(user["id"])).values(is_active=False)
        )
    assert client.get(BASE + "/auth/me", headers=auth).status_code == 401
    assert client.get(BASE + "/workspaces", headers=auth).status_code == 401
    assert client.post(BASE + "/auth/refresh", headers=HEADERS).status_code == 401


def test_workspace_admin_member_outsider(client):
    owner, admin = register_login(client, "Owner")
    member, member_auth = register_login(client, "Member")
    _, outsider = register_login(client, "Outsider")
    wid = workspace(client, admin)
    other = workspace(client, outsider)
    add_member(client, admin, wid, member)
    path = f"{BASE}/workspaces/{wid}"
    visible = client.get(BASE + "/workspaces", headers=member_auth).json()
    assert {row["id"] for row in visible["items"]} == {wid}
    assert client.get(path, headers=member_auth).status_code == 200
    assert client.get(path, headers=outsider).status_code == 404
    assert client.get(f"{BASE}/workspaces/{other}", headers=admin).status_code == 404
    assert (
        client.patch(path, headers=member_auth, json={"name": "Forbidden"}).status_code
        == 403
    )
    assert client.get(path + "/members", headers=member_auth).status_code == 403
    assert (
        client.patch(path, headers=admin, json={"name": "Updated"}).status_code == 200
    )
    assert (
        client.delete(path + f"/members/{owner['id']}", headers=admin).status_code
        == 409
    )
    assert (
        client.delete(path + f"/members/{member['id']}", headers=admin).status_code
        == 204
    )
    assert client.get(path, headers=member_auth).status_code == 404


def test_nested_document_isolation_and_admin_mutation(client, engine):
    owner, admin = register_login(client, "Owner")
    member, member_auth = register_login(client, "Member")
    _, outsider = register_login(client, "Outsider")
    wid = workspace(client, admin)
    other = workspace(client, admin, "Second")
    add_member(client, admin, wid, member)
    did = uuid4()
    with Session(engine) as db:
        workspace_service.register_uploaded_document(
            db,
            UUID(owner["id"]),
            UUID(wid),
            DocumentRegistration(
                document_id=did,
                filename="synthetic.txt",
                mime_type="text/plain",
                size_bytes=20,
                sha256="a" * 64,
            ),
        )
    path = f"{BASE}/workspaces/{wid}/documents"
    assert client.get(path, headers=member_auth).json()["total"] == 1
    assert client.get(path + f"/{did}", headers=member_auth).status_code == 200
    assert client.get(path, headers=outsider).status_code == 404
    assert (
        client.get(
            f"{BASE}/workspaces/{other}/documents/{did}", headers=admin
        ).status_code
        == 404
    )
    assert client.delete(path + f"/{did}", headers=member_auth).status_code == 403
    assert client.post(path + f"/{did}/retry", headers=member_auth).status_code == 403
    assert client.post(path + f"/{did}/retry", headers=admin).status_code == 409
    r = client.delete(path + f"/{did}", headers=admin)
    assert r.status_code == 202 and r.json()["status"] == "DELETING"


def test_client_supplied_actor_not_accepted(client):
    _, admin = register_login(client, "Owner")
    r = client.post(
        BASE + "/workspaces",
        headers=admin,
        json={"name": "Spoof", "created_by": str(uuid4())},
    )
    assert r.status_code == 422
    assert client.get(BASE + "/workspaces?limit=101", headers=admin).status_code == 422
