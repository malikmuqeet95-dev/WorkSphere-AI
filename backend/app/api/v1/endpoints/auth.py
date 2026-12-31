"""HTTP authentication endpoints; browser refresh tokens never enter JSON."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from redis import Redis

from app.api.v1.http_security import (
    COOKIE_PATH,
    REFRESH_COOKIE,
    Actor,
    AuthConfig,
    Db,
    HttpConfig,
    SecureRoute,
    require_browser_origin,
)
from app.core.auth_rate_limit import enforce, get_rate_redis
from app.core.tokens import InvalidToken
from app.schemas.auth import Login, ProfileUpdate, Register, UserProfile
from app.services import accounts, auth_sessions

router = APIRouter(prefix="/auth", tags=["authentication"], route_class=SecureRoute)
RateClient = Annotated[Redis, Depends(get_rate_redis)]
BrowserGuard = Depends(require_browser_origin)


class AccessResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


def ip_of(request: Request) -> str:
    # Do not trust raw X-Forwarded-For. Configure trusted proxy IPs at deployment.
    return request.client.host if request.client else "unknown"


def issue_cookie(
    response: Response, grant: auth_sessions.SessionGrant, cfg: HttpConfig
) -> AccessResponse:
    seconds = max(
        0, int((grant.refresh_expires_at - datetime.now(UTC)).total_seconds())
    )
    response.set_cookie(
        REFRESH_COOKIE,
        grant.refresh_token,
        max_age=seconds,
        expires=grant.refresh_expires_at.astimezone(UTC),
        httponly=True,
        secure=cfg.auth_cookie_secure,
        samesite="none" if cfg.auth_cookie_secure else "lax",
        path=COOKIE_PATH,
    )
    return AccessResponse(access_token=grant.access_token, expires_in=grant.expires_in)


@router.post(
    "/register",
    status_code=201,
    response_model=UserProfile,
    dependencies=[BrowserGuard],
)
def register(
    data: Register, request: Request, db: Db, cfg: AuthConfig, redis: RateClient
):
    enforce(redis, cfg, action="register", ip=ip_of(request))
    return accounts.register(db, data)


@router.post("/login", response_model=AccessResponse, dependencies=[BrowserGuard])
def login(
    data: Login,
    request: Request,
    response: Response,
    db: Db,
    cfg: AuthConfig,
    http: HttpConfig,
    redis: RateClient,
):
    enforce(redis, cfg, action="login", ip=ip_of(request), email=data.email)
    grant = auth_sessions.login(db, data, cfg)
    return issue_cookie(response, grant, http)


@router.post("/refresh", response_model=AccessResponse, dependencies=[BrowserGuard])
def refresh(
    request: Request,
    response: Response,
    db: Db,
    cfg: AuthConfig,
    http: HttpConfig,
    redis: RateClient,
):
    enforce(redis, cfg, action="refresh", ip=ip_of(request))
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise InvalidToken("Missing refresh cookie")
    return issue_cookie(response, auth_sessions.refresh(db, raw, cfg), http)


@router.post(
    "/logout", status_code=204, response_class=Response, dependencies=[BrowserGuard]
)
def logout(
    request: Request, db: Db, cfg: AuthConfig, http: HttpConfig, redis: RateClient
):
    enforce(redis, cfg, action="logout", ip=ip_of(request))
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw:
        auth_sessions.logout(db, raw)
    response = Response(status_code=204)
    response.delete_cookie(
        REFRESH_COOKIE,
        path=COOKIE_PATH,
        secure=http.auth_cookie_secure,
        httponly=True,
        samesite="none" if http.auth_cookie_secure else "lax",
    )
    return response


@router.get("/me", response_model=UserProfile)
def me(db: Db, actor: Actor):
    return accounts.profile(db, actor)


@router.patch("/me", response_model=UserProfile)
def update_me(data: ProfileUpdate, db: Db, actor: Actor):
    return accounts.update_profile(db, actor, data)
