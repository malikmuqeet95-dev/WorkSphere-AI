import hashlib
import io
import zipfile
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pymupdf
import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.endpoints import files
from app.api.v1.http_security import authenticated_user, get_api_db
from app.ingestion import service, storage
from app.ingestion.parsers import ParseRejected, parse
from app.ingestion.settings import MAX_FILE, StorageSettings
from app.ingestion.storage import ObjectStore, StorageUnavailable
from app.ingestion.validation import FileRejected, validate_upload
from app.services import workspace as workspace_service


def sample_pdf():
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), "Sample policy")
        return pdf.tobytes()


def sample_docx():
    document = Document()
    document.add_paragraph("Sample policy")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "One"
    table.cell(0, 1).text = "Two"
    result = io.BytesIO()
    document.save(result)
    return result.getvalue()


@pytest.mark.parametrize(
    "name,data,locator",
    [
        ("a.pdf", sample_pdf(), {"page": 1}),
        ("a.docx", sample_docx(), {"paragraph": 1}),
        ("a.txt", "héllo".encode(), {"line": 1}),
        ("a.csv", b"one,two\n", {"row": 1, "line_end": 1}),
    ],
)
def test_formats(name, data, locator):
    receipt = validate_upload(name, data)
    assert receipt.sha256 == hashlib.sha256(data).hexdigest()
    assert parse(name, data)[0].locator == locator


@pytest.mark.parametrize(
    "name,data,status",
    [
        ("../x.txt", b"hi", 422),
        ("x.exe", b"hi", 415),
        ("x.txt", b"", 422),
        ("x.txt", b"\xff", 422),
        ("x.pdf", b"fake", 422),
        ("x.docx", b"fake", 422),
        ("x.txt", b"x" * (MAX_FILE + 1), 413),
    ],
)
def test_rejected_upload(name, data, status):
    with pytest.raises(FileRejected) as exc:
        validate_upload(name, data)
    assert exc.value.status == status


def test_docx_zip_traversal():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("../danger", "x")
        archive.writestr("[Content_Types].xml", "")
        archive.writestr("word/document.xml", "")
    with pytest.raises(FileRejected):
        validate_upload("x.docx", stream.getvalue())


@pytest.mark.parametrize(
    "name,data,code",
    [
        ("a.txt", b"  \n", "NO_EXTRACTABLE_TEXT"),
        ("a.csv", b'"unterminated', "PARSER_REJECTED"),
        ("a.txt", b"x" * 2_000_001, "EXTRACTION_LIMIT"),
    ],
)
def test_parser_rejections(name, data, code):
    with pytest.raises(ParseRejected) as exc:
        parse(name, data)
    assert exc.value.code == code


def test_storage_integrity():
    body = b"data"
    client = SimpleNamespace(
        get_object=lambda **_: {"ContentLength": len(body), "Body": io.BytesIO(body)}
    )
    store = ObjectStore(client, "test")
    assert (
        store.get("key", expected_size=4, expected_sha=hashlib.sha256(body).hexdigest())
        == body
    )
    with pytest.raises(StorageUnavailable):
        store.get("key", expected_sha="0" * 64)


@pytest.fixture
def api(monkeypatch):
    app = FastAPI()
    app.include_router(files.router)
    app.dependency_overrides[get_api_db] = lambda: None
    app.dependency_overrides[authenticated_user] = uuid4

    def uploaded(db, actor, wid, name, data):
        receipt = validate_upload(name, data)
        return dict(
            document_id=receipt.document_id,
            job_id=uuid4(),
            filename=name,
            status="PENDING",
        )

    monkeypatch.setattr(service, "upload", uploaded)
    return TestClient(app), f"/workspaces/{uuid4()}/documents"


def test_multipart_above_json_limit(api):
    client, url = api
    result = client.post(url, files={"file": ("test.txt", b"x" * 20000)})
    assert result.status_code == 202, result.text
    assert result.json()["status"] == "PENDING"


@pytest.mark.parametrize(
    "failure, reason",
    [
        ("missing", "invalid_config:S3_SECRET_KEY"),
        ("invalid", "storage_client_configuration"),
        ("offline", "EndpointConnectionError"),
        ("NoSuchBucket", "bucket_missing"),
        ("AccessDenied", "write_denied"),
    ],
)
def test_upload_dependency_failures_are_safe(monkeypatch, caplog, failure, reason):
    app = FastAPI()
    app.include_router(files.router)
    app.dependency_overrides[get_api_db] = lambda: SimpleNamespace(begin=nullcontext)
    app.dependency_overrides[authenticated_user] = uuid4
    monkeypatch.setattr(workspace_service, "access", lambda *a, **kw: None)

    def settings():
        return StorageSettings(
            _env_file=None,
            s3_access_key="private-value",
            s3_secret_key="" if failure == "missing" else "private-value",
        )

    def put(**kwargs):
        if failure == "offline":
            raise EndpointConnectionError(endpoint_url="private-value")
        raise ClientError(
            {"Error": {"Code": failure, "Message": "private-value"}}, "PutObject"
        )

    def client(*args, **kwargs):
        if failure == "invalid":
            raise ValueError("private-value")
        return SimpleNamespace(put_object=put)

    monkeypatch.setattr(storage, "storage_settings", settings)
    monkeypatch.setattr(storage.boto3, "client", client)
    response = TestClient(app).post(
        f"/workspaces/{uuid4()}/documents",
        files={"file": ("private-value.txt", b"private-value")},
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "STORAGE_UNAVAILABLE"
    assert response.headers["x-request-id"] in caplog.text
    assert reason in caplog.text
    assert reason not in response.text
    assert "private-value" not in caplog.text + response.text


def test_non_multipart(api):
    client, url = api
    assert client.post(url, json={}).status_code == 415


def test_extra_file(api):
    client, url = api
    assert (
        client.post(
            url, files=[("file", ("a.txt", b"a")), ("file", ("b.txt", b"b"))]
        ).status_code
        == 400
    )


def test_multipart_limit(api):
    client, url = api
    response = client.post(url, files={"file": ("a.txt", b"x" * (MAX_FILE + 65537))})
    assert response.status_code == 413


def test_download_attachment(api, monkeypatch):
    client, url = api
    monkeypatch.setattr(service, "download", lambda *_: ("sample.txt", b"data"))
    result = client.get(f"{url}/{uuid4()}/download")
    assert result.status_code == 200
    assert result.content == b"data"
    assert result.headers["content-disposition"].startswith("attachment;")
    assert result.headers["cache-control"] == "no-store"


def test_no_storage_for_non_admin(monkeypatch):
    db = SimpleNamespace(begin=nullcontext)

    def denied(*args, **kwargs):
        raise workspace_service.Forbidden("Denied")

    monkeypatch.setattr(workspace_service, "access", denied)
    monkeypatch.setattr(
        service, "ObjectStore", lambda: pytest.fail("Forbidden upload must not write")
    )
    with pytest.raises(workspace_service.Forbidden):
        service.upload(db, uuid4(), uuid4(), "a.txt", b"hi")
