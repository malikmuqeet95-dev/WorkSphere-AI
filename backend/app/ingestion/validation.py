"""Bounded upload validation; parsing is a separate background stage."""

import hashlib
import io
import zipfile
from pathlib import PurePosixPath
from uuid import uuid4

from app.ingestion.settings import MAX_FILE
from app.schemas.workspace import DocumentRegistration

MIME = {
    "png": "image/png",
    "jpeg": "image/jpeg",
    "jpg": "image/jpeg",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
    "csv": "text/csv",
}


class FileRejected(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


def inspect_docx(data, *, spreadsheet=False):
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
            if spreadsheet:
                if not {"[Content_Types].xml", "xl/workbook.xml"} <= names or any(
                    n.lower().endswith(".bin")
                    or n.startswith(("xl/externalLinks/", "xl/embeddings/"))
                    for n in names
                ):
                    raise ValueError
                if sum(x.file_size for x in members) > 24000000:
                    raise ValueError
                from defusedxml.ElementTree import iterparse

                for name in names:
                    if name.endswith((".rels", ".xml")):
                        with archive.open(name) as stream:
                            for _, node in iterparse(stream):
                                if node.attrib.get(
                                    "TargetMode"
                                ) == "External" or node.tag.rsplit("}", 1)[-1] in {
                                    "f",
                                    "formula",
                                    "formula1",
                                    "formula2",
                                }:
                                    raise ValueError
                                node.clear()
                return
            if not {"[Content_Types].xml", "word/document.xml"} <= names:
                raise ValueError
    except Exception:
        if spreadsheet:
            raise FileRejected(422, "INVALID_XLSX") from None
        raise FileRejected(422, "INVALID_DOCX") from None


def image_file(data, ext):
    from PIL import Image, ImageOps

    try:
        with Image.open(
            io.BytesIO(data), formats=["PNG" if ext == "png" else "JPEG"]
        ) as image:
            if (
                image.width * image.height > 12000000
                or max(image.size) > 8000
                or getattr(image, "n_frames", 1) != 1
            ):
                raise ValueError
            image.load()
            return ImageOps.exif_transpose(image).convert("RGB")
    except Exception:
        raise FileRejected(422, "INVALID_IMAGE") from None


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
    if extension in {"png", "jpg", "jpeg"}:
        image_file(data, extension)
    if extension == "xlsx":
        inspect_docx(data, spreadsheet=True)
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
