"""Scoped multipart upload and authenticated original-file download."""

from urllib.parse import quote
from uuid import UUID

import anyio
from fastapi import APIRouter, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from app.api.v1.http_security import Actor, ApiProblem, Db, SecureRoute
from app.ingestion import service
from app.ingestion.settings import MAX_FILE
from app.ingestion.storage import StorageUnavailable
from app.ingestion.validation import FileRejected
from app.schemas.phase4 import DocumentQueued

MAX_MULTIPART = MAX_FILE + 64 * 1024


class UploadRoute(SecureRoute):
    async def prepare_request(self, request):
        if request.method != "POST":
            return await super().prepare_request(request)
        if (
            request.headers.get("content-type", "").split(";")[0].strip().lower()
            != "multipart/form-data"
        ):
            raise ApiProblem(415, "UNSUPPORTED_MEDIA", "Expected multipart form data.")
        length = request.headers.get("content-length")
        if length is not None:
            if (
                len(request.headers.getlist("content-length")) != 1
                or not length.isascii()
                or not length.isdecimal()
                or len(length) > 12
            ):
                raise ApiProblem(400, "INVALID_REQUEST", "Invalid Content-Length.")
            if int(length) > MAX_MULTIPART:
                raise ApiProblem(
                    413, "REQUEST_TOO_LARGE", "File exceeds the 20 MiB limit."
                )
        body = bytearray()
        try:
            with anyio.fail_after(60):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > MAX_MULTIPART:
                        raise ApiProblem(
                            413, "REQUEST_TOO_LARGE", "File exceeds the 20 MiB limit."
                        )
                    body.extend(chunk)
        except TimeoutError:
            raise ApiProblem(408, "REQUEST_TIMEOUT", "Upload body timed out.") from None
        received = False

        async def receive():
            nonlocal received
            if not received:
                received = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await request.receive()

        return Request(request.scope, receive=receive)


router = APIRouter(
    prefix="/workspaces/{wid}/documents", tags=["documents"], route_class=UploadRoute
)


@router.post(
    "",
    status_code=202,
    response_model=DocumentQueued,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def upload_document(wid: UUID, request: Request, db: Db, actor: Actor):
    try:
        async with request.form(max_files=1, max_fields=0) as form:
            file = form.get("file")
            if len(form) != 1 or not isinstance(file, UploadFile):
                raise ApiProblem(422, "INVALID_FILE", "Provide exactly one file.")
            data = await file.read(MAX_FILE + 1)
            return await run_in_threadpool(
                service.upload, db, actor, wid, file.filename, data
            )
    except FileRejected as exc:
        raise ApiProblem(
            exc.status, exc.code, "File rejected. Check file type, contents and size."
        ) from None
    except StorageUnavailable:
        raise ApiProblem(
            503, "STORAGE_UNAVAILABLE", "Object storage unavailable."
        ) from None


@router.get(
    "/{did}/download",
    response_class=Response,
    responses={
        200: {
            "content": {
                "application/octet-stream": {
                    "schema": {"type": "string", "format": "binary"}
                }
            }
        }
    },
)
def download_document(wid: UUID, did: UUID, db: Db, actor: Actor):
    try:
        name, data = service.download(db, actor, wid, did)
    except StorageUnavailable:
        raise ApiProblem(
            503, "STORAGE_UNAVAILABLE", "Object storage unavailable."
        ) from None
    return Response(
        data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''"
            + quote(name, safe=""),
            "X-Content-Type-Options": "nosniff",
        },
    )
