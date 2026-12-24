"""Bounded, layout-aware extraction without chunking, OCR or AI calls."""

import csv
import io
from dataclasses import dataclass

import pymupdf
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.ingestion.validation import FileRejected, inspect_docx

MAX_CHARS = 2_000_000
MAX_UNITS = 10_000
MAX_PAGES = 500
MAX_COLUMNS = 200


class ParseRejected(Exception):
    def __init__(self, code):
        self.code = code


@dataclass(frozen=True)
class Unit:
    text: str
    locator: dict[str, int]


def parse(filename, data):
    units = []
    chars = 0

    def add(value, **locator):
        nonlocal chars
        value = value.replace("\x00", "").strip()
        if not value:
            return
        chars += len(value)
        if chars > MAX_CHARS or len(units) >= MAX_UNITS:
            raise ParseRejected("EXTRACTION_LIMIT")
        units.append(Unit(value, locator))

    ext = filename.rpartition(".")[2].lower()
    try:
        if ext == "pdf":
            with pymupdf.open(stream=data, filetype="pdf") as pdf:
                if pdf.is_encrypted or pdf.needs_pass:
                    raise ParseRejected("ENCRYPTED_PDF")
                if len(pdf) > MAX_PAGES:
                    raise ParseRejected("EXTRACTION_LIMIT")
                for index, page in enumerate(pdf, 1):
                    add(page.get_text(sort=True), page=index)
        elif ext == "docx":
            inspect_docx(data)
            doc = Document(io.BytesIO(data))
            paragraph_count = table_count = 0
            for block in doc.iter_inner_content():
                if isinstance(block, Paragraph):
                    paragraph_count += 1
                    add(block.text, paragraph=paragraph_count)
                elif isinstance(block, Table):
                    table_count += 1
                    for index, row in enumerate(block.rows, 1):
                        add(
                            " | ".join(cell.text for cell in row.cells),
                            table=table_count,
                            row=index,
                        )
        elif ext == "txt":
            for index, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
                add(line, line=index)
        elif ext == "csv":
            reader = csv.reader(
                io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True
            )
            for index, row in enumerate(reader, 1):
                if index > MAX_UNITS or len(row) > MAX_COLUMNS:
                    raise ParseRejected("EXTRACTION_LIMIT")
                if any(cell.strip() for cell in row):
                    add(" | ".join(row), row=index, line_end=reader.line_num)
        else:
            raise ParseRejected("UNSUPPORTED_FILE")
    except ParseRejected:
        raise
    except FileRejected as exc:
        raise ParseRejected(exc.code) from None
    except Exception:
        raise ParseRejected("PARSER_REJECTED") from None
    if not units:
        raise ParseRejected("NO_EXTRACTABLE_TEXT")
    return units
