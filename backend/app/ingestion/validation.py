"""Bounded upload validation; parsing is a separate background stage."""

import hashlib
import io
import zipfile
from pathlib import PurePosixPath
from uuid import uuid4

from app.ingestion.settings import MAX_FILE
from app.schemas.phase4 import DocumentRegistration

MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
    "csv": "text/csv",
}


class FileRejected(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


def inspect_docx(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            if (
                len(members) > 1000
                or sum(x.file_size for x in members) > 100 * 1024 * 1024
            ):
                raise ValueError
            names = set()
            for member in members:
                name = member.filename
                path = PurePosixPath(name)
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or "\\" in name
                    or ":" in name
                    or member.flag_bits & 1
                    or name in names
                ):
                    raise ValueError
                names.add(name)
            if not {"[Content_Types].xml", "word/document.xml"} <= names:
                raise ValueError
    except (zipfile.BadZipFile, ValueError, OSError):
        raise FileRejected(422, "INVALID_DOCX") from None


def validate_upload(filename, data):
    if (
        not filename
        or len(filename) > 255
        or filename != filename.strip()
        or any(c in "/\\:" or ord(c) < 32 or ord(c) == 127 for c in filename)
    ):
        raise FileRejected(422, "INVALID_FILENAME")
    if len(data) > MAX_FILE:
        raise FileRejected(413, "FILE_TOO_LARGE")
    if not data:
        raise FileRejected(422, "EMPTY_FILE")
    extension = filename.rpartition(".")[2].lower()
    if extension not in MIME or "." not in filename:
        raise FileRejected(415, "UNSUPPORTED_FILE")
    if extension == "pdf" and not data.startswith(b"%PDF-"):
        raise FileRejected(422, "INVALID_PDF")
    if extension == "docx":
        inspect_docx(data)
    if extension in {"txt", "csv"}:
        try:
            if "\x00" in data.decode("utf-8-sig"):
                raise UnicodeError
        except UnicodeError:
            raise FileRejected(422, "INVALID_TEXT_ENCODING") from None
    return DocumentRegistration(
        document_id=uuid4(),
        filename=filename,
        mime_type=MIME[extension],
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
    )
