"""HTTP boundary tests, using fake rate store and mocked services (no DB)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.api.v1.endpoints import auth, documents, workspaces
from app.api.v1.http_security import configure_phase5_cors, get_api_db
from app.core.auth_config import AuthSettings, get_auth_settings
from app.core.auth_rate_limit import get_rate_redis
from app.core.http_auth_config import HttpAuthSettings, get_http_auth_settings
from app.core.tokens import issue_access
from app.schemas.auth import UserProfile
from app.services import accounts, auth_sessions

ORIGIN = "http://localhost:3000"
HEADERS = {"Origin": ORIGIN, "X-CSRF-Protection": "1"}
PASSWORD = "synthetic-not-real-password-123"
EMAIL = "demo@example.com"


class MemoryRedis:
    """Only a route-test double. Actual Lua/TTL tested separately against Redis."""

    def __init__(self):
        self.counts = {}
        self.broken = False

    def eval(self, script, number, key, seconds):
        if self.broken:
            raise RedisConnectionError("Synthetic test outage")
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key], seconds


@pytest.fixture
def context(monkeypatch):
    cfg = AuthSettings(auth_jwt_secret="x" * 80, _env_file=None)
    http = HttpAuthSettings(
        auth_allowed_origins=ORIGIN, auth_cookie_secure=False, _env_file=None
    )
    rate = MemoryRedis()
    uid = uuid4()
    now = datetime.now(UTC)
    profile = UserProfile(
        id=uid,
        email=EMAIL,
        full_name="Demo",
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    monkeypatch.setattr(accounts, "profile", lambda db, user: profile)
    monkeypatch.setattr(accounts, "register", lambda db, data: profile)
    monkeypatch.setattr(
        auth_sessions,
        "login",
        lambda db, data, cfg: auth_sessions.SessionGrant(
            issue_access(uid, cfg), "a" * 64, now + timedelta(days=7)
        ),
    )
    api = FastAPI()
    for router in (auth.router, workspaces.router, documents.router):
        api.include_router(router, prefix="/api/v1")
    api.dependency_overrides.update(
        {
            get_api_db: lambda: None,
            get_auth_settings: lambda: cfg,
            get_http_auth_settings: lambda: http,
            get_rate_redis: lambda: rate,
        }
    )
    monkeypatch.setattr("app.api.v1.http_security.get_http_auth_settings", lambda: http)
    configure_phase5_cors(api)
    with TestClient(api, base_url="http://localhost:8000") as client:
        yield client, cfg, http, rate, uid


def test_registration_public_profile(context):
    client, *_ = context
    r = client.post(
        "/api/v1/auth/register",
        headers=HEADERS,
        json={"email": EMAIL, "full_name": "Demo", "password": PASSWORD},
    )
    assert r.status_code == 201
    assert "password" not in r.text and r.headers["cache-control"] == "no-store"


def test_login_cookie_and_response(context):
    client, *_ = context
    r = client.post(
        "/api/v1/auth/login",
        headers=HEADERS,
        json={"email": EMAIL, "password": PASSWORD},
    )
    assert r.status_code == 200
    assert set(r.json()) == {"access_token", "token_type", "expires_in"}
    cookie = r.headers["set-cookie"].lower()
    assert (
        "httponly" in cookie
        and "samesite=lax" in cookie
        and "path=/api/v1/auth" in cookie
    )
    assert "a" * 64 not in r.text


def test_production_cookie_is_secure(context):
    client, _, http, *_ = context
    http.auth_cookie_secure = True
    r = client.post(
        "/api/v1/auth/login",
        headers=HEADERS,
        json={"email": EMAIL, "password": PASSWORD},
    )
    assert r.status_code == 200 and "secure" in r.headers["set-cookie"].lower()


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": ORIGIN},
        {"Origin": "https://evil.example", "X-CSRF-Protection": "1"},
    ],
)
def test_csrf_rejected(context, headers):
    client, *_ = context
    r = client.post(
        "/api/v1/auth/login",
        headers=headers,
        json={"email": EMAIL, "password": PASSWORD},
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF_REJECTED"


def test_cors_preflight(context):
    client, *_ = context
    headers = {
        "Origin": ORIGIN,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-csrf-protection",
    }
    r = client.options("/api/v1/auth/login", headers=headers)
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == ORIGIN
    assert r.headers["access-control-allow-credentials"] == "true"
    headers["Origin"] = "https://evil.example"
    denied = client.options("/api/v1/auth/login", headers=headers)
    assert denied.status_code == 400
    assert "access-control-allow-origin" not in denied.headers


def test_validation_no_password_echo(context):
    client, *_ = context
    r = client.post(
        "/api/v1/auth/login",
        headers=HEADERS,
        json={"email": "invalid", "password": PASSWORD, "unexpected": PASSWORD},
    )
    assert r.status_code == 422
    assert PASSWORD not in r.text and r.json()["error"]["details"] == []


def test_body_size_limit(context):
    client, *_ = context
    r = client.post("/api/v1/auth/login", headers=HEADERS, content=b"x" * 17000)
    assert r.status_code == 413


def test_streaming_body_size_limit(context):
    client, *_ = context
    r = client.post(
        "/api/v1/auth/login", headers=HEADERS, content=iter([b"x" * 9000, b"y" * 9000])
    )
    assert r.status_code == 413


def test_bearer_required_and_invalid(context):
    client, *_ = context
    for headers in (
        {},
        {"Authorization": "Bearer invalid"},
        {"Authorization": "Basic abc"},
    ):
        r = client.get("/api/v1/auth/me", headers=headers)
        assert r.status_code == 401
        assert r.headers["www-authenticate"] == "Bearer"


def test_bearer_valid(context):
    client, cfg, _, _, uid = context
    r = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {issue_access(uid, cfg)}"}
    )
    assert r.status_code == 200 and r.json()["id"] == str(uid)


def test_login_limited_and_retry_after(context):
    client, *_ = context
    for i in range(6):
        r = client.post(
            "/api/v1/auth/login",
            headers=HEADERS,
            json={"email": EMAIL, "password": PASSWORD},
        )
        assert r.status_code == (200 if i < 5 else 429)
    assert int(r.headers["retry-after"]) >= 1


def test_rate_dependency_failure_closed(context):
    client, _, _, redis, _ = context
    redis.broken = True
    r = client.post(
        "/api/v1/auth/login",
        headers=HEADERS,
        json={"email": EMAIL, "password": PASSWORD},
    )
    assert r.status_code == 503 and "outage" not in r.text


def test_refresh_requires_cookie_and_csrf(context):
    client, *_ = context
    assert client.post("/api/v1/auth/refresh", headers=HEADERS).status_code == 401
    assert client.post("/api/v1/auth/refresh").status_code == 403


def test_logout_clears_cookie(context):
    client, *_ = context
    r = client.post("/api/v1/auth/logout", headers=HEADERS)
    assert r.status_code == 204 and r.content == b""
    assert "max-age=0" in r.headers["set-cookie"].lower()


@pytest.mark.parametrize(
    "path",
    [
        "/workspaces",
        f"/workspaces/{uuid4()}",
        f"/workspaces/{uuid4()}/members",
        f"/workspaces/{uuid4()}/documents",
    ],
)
def test_resources_require_auth(context, path):
    client, *_ = context
    assert client.get("/api/v1" + path).status_code == 401


def test_register_rate_limited(context):
    client, *_ = context
    for i in range(6):
        r = client.post(
            "/api/v1/auth/register",
            headers=HEADERS,
            json={"email": EMAIL, "password": PASSWORD, "full_name": "Demo"},
        )
        assert r.status_code == (201 if i < 5 else 429)


def test_account_limit_applies_across_ips(context):
    from app.core.auth_rate_limit import RateLimited, enforce

    _, cfg, _, redis, _ = context
    for i in range(5):
        enforce(redis, cfg, action="login", ip=f"test-ip-{i}", email=EMAIL)
    with pytest.raises(RateLimited):
        enforce(redis, cfg, action="login", ip="different-ip", email=EMAIL)


def test_bad_cookie_configuration_rejected():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        HttpAuthSettings(
            auth_cookie_secure=False,
            auth_allowed_origins="https://app.example.com",
            _env_file=None,
        )
    with pytest.raises(ValidationError):
        HttpAuthSettings(auth_allowed_origins="*", _env_file=None)


def test_rate_limit_keys_hide_identity(context):
    from app.core.auth_rate_limit import counter_key

    _, cfg, _, _, _ = context
    key = counter_key(cfg, "login-account", EMAIL)
    assert EMAIL not in key and key.startswith("worksphere:auth:rate:v1:")
