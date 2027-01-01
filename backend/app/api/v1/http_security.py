"""Shared API dependency helpers and credential-safe error boundary."""

import logging
from collections.abc import Iterator
from functools import partial
from time import monotonic
from typing import Annotated
from uuid import UUID, uuid4

import anyio
from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis import Redis
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from app.core.auth_config import AuthSettings, get_auth_settings
from app.core.auth_rate_limit import RateLimited, RateUnavailable, get_rate_redis
from app.core.http_auth_config import HttpAuthSettings, get_http_auth_settings
from app.core.tokens import InvalidToken, decode_access
from app.db import session as database
from app.ingestion.storage import StorageUnavailable
from app.security.resource_limits import enforce_resource
from app.services import accounts
from app.services import workspace as workspace_service

logger = logging.getLogger(__name__)
MAX_JSON_BYTES = 16 * 1024
REFRESH_COOKIE = "worksphere_refresh"
COOKIE_PATH = "/api/v1/auth"
CSRF_HEADER = "X-CSRF-Protection"


class ApiProblem(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def error_response(
    status: int, code: str, message: str, request_id: str, headers: dict | None = None
) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": request_id,
                "details": [],
            }
        },
        headers=headers,
    )


async def bounded_request(request: Request) -> Request:
    if request.method not in {"POST", "PATCH", "PUT", "DELETE"}:
        return request
    length = request.headers.get("content-length")
    if length is not None:
        if (
            len(request.headers.getlist("content-length")) != 1
            or len(length) > 12
            or not length.isascii()
            or not length.isdecimal()
        ):
            raise ApiProblem(400, "INVALID_REQUEST", "Invalid Content-Length.")
        if int(length) > MAX_JSON_BYTES:
            raise ApiProblem(
                413, "REQUEST_TOO_LARGE", "Request body exceeds the limit."
            )
    body = bytearray()
    try:
        with anyio.fail_after(20):
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_JSON_BYTES:
                    raise ApiProblem(
                        413, "REQUEST_TOO_LARGE", "Request body exceeds the limit."
                    )
                body.extend(chunk)
    except TimeoutError:
        raise ApiProblem(408, "REQUEST_TIMEOUT", "Request body timed out.") from None
    received = False

    async def receive():
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}
        return await request.receive()

    return Request(request.scope, receive=receive)


class SecureRoute(APIRoute):
    """Credential-safe error boundary; default limit remains small JSON."""

    async def prepare_request(self, request: Request) -> Request:
        return await bounded_request(request)

    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            request_id = str(uuid4())
            started = monotonic()
            error = partial(error_response, request_id=request_id)
            try:
                response = await original(await self.prepare_request(request))
            except ApiProblem as exc:
                response = error(exc.status, exc.code, exc.message)
            except StorageUnavailable as exc:
                logger.error(
                    "Object storage unavailable; request_id=%s route=%s reason=%s",
                    request_id,
                    self.path,
                    exc.reason,
                )
                response = error(
                    503, "STORAGE_UNAVAILABLE", "Object storage unavailable."
                )
            except RequestValidationError:
                # FastAPI's default error includes rejected input (e.g. passwords).
                response = error(422, "VALIDATION_ERROR", "Invalid request data.")
            except (
                InvalidToken,
                accounts.InvalidCredentials,
                workspace_service.Unauthorized,
            ):
                response = error(
                    401,
                    "UNAUTHENTICATED",
                    "Authentication is required or invalid.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            except (accounts.DuplicateEmail, workspace_service.Conflict):
                response = error(
                    409, "CONFLICT", "The operation conflicts with existing data."
                )
            except workspace_service.NotFound:
                response = error(404, "NOT_FOUND", "Resource not found.")
            except workspace_service.Forbidden:
                response = error(403, "FORBIDDEN", "Administrator permission required.")
            except RateLimited as exc:
                response = error(
                    429,
                    "RATE_LIMITED",
                    "Too many requests. Try again later.",
                    headers={"Retry-After": str(exc.retry_after)},
                )
            except (RateUnavailable, OperationalError):
                response = error(
                    503, "DEPENDENCY_UNAVAILABLE", "Service temporarily unavailable."
                )
            except HTTPException as exc:
                response = error(exc.status_code, "HTTP_ERROR", "Request rejected.")
            except SQLAlchemyError:
                logger.error("Database operation failed; request_id=%s", request_id)
                response = error(500, "INTERNAL_ERROR", "Internal server error.")
            except Exception as exc:
                # Do not log exception strings, request bodies,
                # headers, or SQL bind values.
                frame = exc.__traceback__
                while frame and frame.tb_next:
                    frame = frame.tb_next
                logger.error(
                    "API operation failed; request_id=%s route=%s type=%s at=%s:%s",
                    request_id,
                    self.path,
                    type(exc).__name__,
                    frame.tb_frame.f_code.co_name if frame else "unknown",
                    frame.tb_lineno if frame else 0,
                )
                response = error(500, "INTERNAL_ERROR", "Internal server error.")
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "no-referrer"
            # Route templates only; never request paths, query strings, bodies or
            # downstream error text. SSE timing is time-to-response, not full stream.
            logger.info(
                "API response route=%s method=%s status=%s elapsed_ms=%d request_id=%s",
                self.path,
                request.method,
                response.status_code,
                round((monotonic() - started) * 1000),
                request_id,
            )
            return response

        return handler


def get_api_db() -> Iterator[Session]:
    getter = getattr(database, "get_engine", None)
    engine = getter() if callable(getter) else getattr(database, "engine", None)
    if not isinstance(engine, Engine):
        raise RuntimeError("Synchronous PostgreSQL engine required")
    with Session(engine) as db:
        yield db


Db = Annotated[Session, Depends(get_api_db)]
AuthConfig = Annotated[AuthSettings, Depends(get_auth_settings)]
HttpConfig = Annotated[HttpAuthSettings, Depends(get_http_auth_settings)]
bearer = HTTPBearer(auto_error=False)


def authenticated_user(
    request: Request,
    db: Db,
    settings: AuthConfig,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    rate: Annotated[Redis, Depends(get_rate_redis)],
) -> UUID:
    if credentials is None:
        raise InvalidToken("Bearer token required")
    uid = decode_access(credentials.credentials, settings)
    # The service owns a short read transaction and validates active account.
    # Subsequent business services open their own transaction and check again.
    accounts.profile(db, uid)
    route = getattr(request.scope.get("route"), "path", "")
    enforce_resource(rate, settings, uid, request.method, route)
    return uid


Actor = Annotated[UUID, Depends(authenticated_user)]


def require_browser_origin(request: Request, settings: HttpConfig) -> None:
    if request.headers.getlist("origin") not in [
        [origin] for origin in settings.origins
    ] or request.headers.getlist(CSRF_HEADER) != ["1"]:
        raise ApiProblem(
            403, "CSRF_REJECTED", "Untrusted origin or missing CSRF header."
        )


def configure_phase5_cors(app: FastAPI) -> None:
    """Call once at app construction, replacing any old CORS policy."""
    settings = get_http_auth_settings()
    # Remove only existing CORS middleware; preserve all other middleware.
    if app.middleware_stack is not None:
        raise RuntimeError("Configure CORS before application startup")
    app.user_middleware[:] = [
        m for m in app.user_middleware if m.cls is not CORSMiddleware
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", CSRF_HEADER],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
