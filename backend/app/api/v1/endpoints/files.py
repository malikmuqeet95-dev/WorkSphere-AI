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
from app.schemas.workspace import DocumentQueued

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


UPLOAD_SCHEMA = {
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
}


@router.post(
    "",
    status_code=202,
    response_model=DocumentQueued,
    openapi_extra=UPLOAD_SCHEMA,
)
async def upload_document(wid: UUID, request: Request, db: Db, actor: Actor):
    return await store_file(wid, request, db, actor)


@router.post(
    "/{did}/versions",
    status_code=202,
    response_model=DocumentQueued,
    openapi_extra=UPLOAD_SCHEMA,
)
async def upload_version(wid: UUID, did: UUID, request: Request, db: Db, actor: Actor):
    return await store_file(wid, request, db, actor, did)


async def store_file(wid, request, db, actor, previous=None):
    try:
        async with request.form(max_files=1, max_fields=0) as form:
            file = form.get("file")
            if len(form) != 1 or not isinstance(file, UploadFile):
                raise ApiProblem(422, "INVALID_FILE", "Provide exactly one file.")
            data = await file.read(MAX_FILE + 1)
            return await run_in_threadpool(
                service.upload,
                db,
                actor,
                wid,
                file.filename,
                data,
                *([previous] if previous else []),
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


@router.get("/{did}/preview")
def preview(wid: UUID, did: UUID, db: Db, actor: Actor, page: int = 1):
    """Return inert text, CSV cells or a rasterized PDF page, never active content."""
    import base64
    import csv
    import io

    import pymupdf

    from app.ingestion.parsers import ParseRejected, parse
    from app.services import workspace as workspace_service

    if not 1 <= page <= 500:
        raise workspace_service.NotFound()
    try:
        name, data = service.download(db, actor, wid, did)
        ext = name.lower().rsplit(".", 1)[-1]
        if ext in {"png", "jpg", "jpeg"}:
            from app.ingestion.validation import image_file

            image = image_file(data, ext)
            image.thumbnail((1400, 1400))
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            return {"png": base64.b64encode(buffer.getvalue()).decode(), "pages": 1}
        if ext == "pdf":
            with pymupdf.open(stream=data, filetype="pdf") as pdf:
                if pdf.needs_pass or page > len(pdf):
                    raise workspace_service.NotFound()
                sheet = pdf[page - 1]
                scale = min(2, 1400 / max(sheet.rect.width, sheet.rect.height, 1))
                pix = sheet.get_pixmap(
                    matrix=pymupdf.Matrix(scale, scale), annots=False
                )
                return {
                    "png": base64.b64encode(pix.tobytes("png")).decode(),
                    "pages": len(pdf),
                }
        units = parse(name, data)
        start = (page - 1) * 100
        if ext == "xlsx":
            return {
                "rows": [
                    [u.locator["sheet"], str(u.locator["row"]), *u.structure["cells"]]
                    for u in units[start : start + 100]
                ],
                "pages": (len(units) + 99) // 100,
            }
        if ext == "csv":
            from itertools import islice

            values = list(
                islice(
                    csv.reader(io.StringIO(data.decode("utf-8-sig"))),
                    start,
                    start + 100,
                )
            )
            return {
                "rows": values,
                "pages": max(
                    1,
                    (
                        sum(
                            1 for _ in csv.reader(io.StringIO(data.decode("utf-8-sig")))
                        )
                        + 99
                    )
                    // 100,
                ),
            }
        return {
            "text": "\n".join(u.text for u in units[start : start + 100]),
            "pages": max(1, (len(units) + 99) // 100),
        }
    except StorageUnavailable:
        raise ApiProblem(503, "STORAGE_UNAVAILABLE", "Preview unavailable.") from None
    except (ValueError, RuntimeError, ParseRejected, FileRejected, csv.Error):
        raise ApiProblem(422, "INVALID_FILE", "Preview unavailable.") from None
