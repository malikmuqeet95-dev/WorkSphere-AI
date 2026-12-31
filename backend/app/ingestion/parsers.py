"""Bounded, layout-aware extraction with selective OCR."""

import csv
import io
import re
from dataclasses import dataclass, field
from time import monotonic

import pymupdf
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import Image

from app.ingestion.ocr import recognize
from app.ingestion.validation import FileRejected, image_file, inspect_docx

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
    locator: dict
    structure: dict = field(default_factory=dict)


def parse(filename, data):
    units = []
    chars = 0

    scans = 0
    deadline = monotonic() + 240

    def scan(image, index):
        nonlocal scans
        scans += 1
        if scans > 32 or monotonic() >= deadline:
            raise ParseRejected("OCR_LIMIT")
        lines = recognize(image, min(30, deadline - monotonic()))
        for box, text, confidence in lines:
            add(
                text,
                page=index,
                ocr=True,
                confidence=confidence,
                box=box,
                width=image.width,
                height=image.height,
            )
        return bool(lines)

    def add(value, structure=None, **locator):
        nonlocal chars
        value = value.replace("\x00", "").strip()
        if not value:
            return
        chars += len(value)
        if chars > MAX_CHARS or len(units) >= MAX_UNITS:
            raise ParseRejected("EXTRACTION_LIMIT")
        info = structure or {}
        if "kind" not in info:
            info["kind"] = (
                "heading"
                if re.match(r"^#{1,6} ", value)
                else "list"
                if re.match(r"^(?:[-*•]|\d+\.) ", value)
                else "paragraph"
            )
        units.append(Unit(value, locator, info))

    ext = filename.rpartition(".")[2].lower()
    try:
        if ext == "pdf":
            with pymupdf.open(stream=data, filetype="pdf") as pdf:
                if pdf.is_encrypted or pdf.needs_pass:
                    raise ParseRejected("ENCRYPTED_PDF")
                if len(pdf) > MAX_PAGES:
                    raise ParseRejected("EXTRACTION_LIMIT")
                for index, page in enumerate(pdf, 1):
                    text = page.get_text(sort=True)
                    if len("".join(text.split())) < 32 and page.get_images(full=True):
                        scale = min(
                            2.5, 2000 / max(page.rect.width, page.rect.height, 1)
                        )
                        pix = page.get_pixmap(
                            matrix=pymupdf.Matrix(scale, scale),
                            colorspace=pymupdf.csRGB,
                            annots=False,
                        )
                        if scan(
                            Image.frombytes(
                                "RGB", (pix.width, pix.height), pix.samples
                            ),
                            index,
                        ):
                            continue
                    for block in page.get_text(
                        "dict",
                        flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES,
                        sort=True,
                    )["blocks"]:
                        lines = block.get("lines", [])
                        for line in lines:
                            spans = line["spans"]
                            heading = any(
                                span["size"] >= 15 or span["flags"] & 16
                                for span in spans
                            )
                            add(
                                "".join(span["text"] for span in spans),
                                page=index,
                                structure={
                                    "bbox": line["bbox"],
                                    **({"kind": "heading"} if heading else {}),
                                },
                            )
        elif ext in {"png", "jpg", "jpeg"}:
            scan(image_file(data, ext), 1)
        elif ext == "docx":
            inspect_docx(data)
            doc = Document(io.BytesIO(data))
            paragraph_count = table_count = 0
            for block in doc.iter_inner_content():
                if isinstance(block, Paragraph):
                    paragraph_count += 1
                    style = block.style.name if block.style else ""
                    add(
                        block.text,
                        paragraph=paragraph_count,
                        structure={
                            "style": style,
                            "kind": "heading"
                            if style.startswith(("Heading", "Title"))
                            else "list"
                            if style.startswith("List")
                            else "paragraph",
                        },
                    )
                elif isinstance(block, Table):
                    table_count += 1
                    for index, row in enumerate(block.rows, 1):
                        add(
                            " | ".join(cell.text for cell in row.cells),
                            structure={
                                "kind": "table",
                                "cells": [cell.text for cell in row.cells],
                            },
                            table=table_count,
                            row=index,
                        )
        elif ext == "txt":
            for index, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
                add(line, line=index)
        elif ext == "xlsx":
            from openpyxl import load_workbook

            inspect_docx(data, spreadsheet=True)
            book = load_workbook(
                io.BytesIO(data), read_only=True, data_only=True, keep_links=False
            )
            try:
                if len(book.worksheets) > 32:
                    raise ParseRejected("EXTRACTION_LIMIT")
                budget = 0
                for sheet in book.worksheets:
                    if sheet.sheet_state != "visible":
                        continue
                    if (
                        not sheet.max_row
                        or not sheet.max_column
                        or sheet.max_row > MAX_UNITS
                        or sheet.max_column > MAX_COLUMNS
                    ):
                        raise ParseRejected("EXTRACTION_LIMIT")
                    budget += sheet.max_row * sheet.max_column
                    if budget > 150000:
                        raise ParseRejected("EXTRACTION_LIMIT")
                    for i, values in enumerate(
                        sheet.iter_rows(
                            values_only=True,
                            max_row=sheet.max_row,
                            max_col=sheet.max_column,
                        ),
                        1,
                    ):
                        cells = ["" if v is None else str(v) for v in values]
                        if any(cells):
                            add(
                                " | ".join(cells),
                                sheet=sheet.title,
                                row=i,
                                structure={"kind": "table", "cells": cells},
                            )
            finally:
                book.close()
        elif ext == "csv":
            reader = csv.reader(
                io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True
            )
            for index, row in enumerate(reader, 1):
                if index > MAX_UNITS or len(row) > MAX_COLUMNS:
                    raise ParseRejected("EXTRACTION_LIMIT")
                if any(cell.strip() for cell in row):
                    add(
                        " | ".join(row),
                        row=index,
                        line_end=reader.line_num,
                        structure={"kind": "table", "cells": row},
                    )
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
