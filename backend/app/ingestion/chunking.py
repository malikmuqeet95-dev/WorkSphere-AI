"""Bounded source-aware token chunking, preserving all nonempty source units."""

import bisect
import unicodedata
from dataclasses import dataclass
from uuid import UUID, uuid5

from app.ingestion.parsers import ParseRejected

CHUNKING_VERSION = "source-offsets-v1"
MAX_CHUNKS = 6000


@dataclass(frozen=True)
class Chunk:
    id: UUID
    index: int
    text: str
    token_count: int
    locator: dict
    metadata: dict


def normalize(value: str) -> str:
    # Preserve punctuation, case, numbers and Unicode; collapse spacing.
    value = unicodedata.normalize("NFC", value)
    value = "".join(
        " " if c.isspace() else c
        for c in value
        if c.isspace() or unicodedata.category(c) != "Cc"
    )
    return " ".join(value.split())


def chunk_units(
    units, tokenizer, did, generation, filename, mime, sha, *, target=510, overlap=64
):
    """Tokenizer must have truncation/padding disabled. Target excludes specials."""
    if not (0 <= overlap < target <= 510):
        raise ValueError("Invalid chunk settings")
    pieces, starts, ends, sources = [], [], [], []
    cursor = 0
    for unit in units:
        text = normalize(unit.text)
        if not text:
            continue
        pieces.append(text)
        starts.append(cursor)
        cursor += len(text)
        ends.append(cursor)
        sources.append(dict(unit.locator))
        cursor += 1
    combined = "\n".join(pieces)
    if not combined:
        raise ParseRejected("NO_EXTRACTABLE_TEXT")
    encoding = tokenizer.encode(combined, add_special_tokens=False)
    offsets = [(a, b) for a, b in encoding.offsets if b > a]
    if not offsets:
        raise ParseRejected("NO_EXTRACTABLE_TEXT")
    chunks = []
    start = 0
    while start < len(offsets):
        end = min(start + target, len(offsets))
        while end > start:
            left, right = offsets[start][0], offsets[end - 1][1]
            content = combined[left:right].strip()
            count = len(tokenizer.encode(content, add_special_tokens=False).ids)
            if content and 0 < count <= target:
                break
            end -= 1
        if end <= start:
            raise ParseRejected("CHUNKING_LIMIT")
        first = bisect.bisect_right(ends, left)
        last = bisect.bisect_left(starts, right)
        span = sources[first:last]
        if not span:
            raise ParseRejected("CHUNKING_LIMIT")
        index = len(chunks)
        chunks.append(
            Chunk(
                id=uuid5(did, f"{generation}:{CHUNKING_VERSION}:{index}"),
                index=index,
                text=content,
                token_count=count,
                locator={"start": span[0], "end": span[-1]},
                metadata={
                    "filename": filename,
                    "mime_type": mime,
                    "source_sha256": sha,
                    "source_units": span,
                    "chunking_version": CHUNKING_VERSION,
                    "normalized_char_start": left,
                    "normalized_char_end": right,
                },
            )
        )
        if len(chunks) > MAX_CHUNKS:
            raise ParseRejected("CHUNKING_LIMIT")
        if end == len(offsets):
            break
        start = max(start + 1, end - overlap)
    return chunks


def structured_chunks(
    units, tokenizer, did, generation, filename, mime, sha, *, target=384, overlap=48
):
    """Keep section and table boundaries while reusing the v1 offset splitter."""
    from itertools import groupby

    from app.ingestion.parsers import Unit

    output = []
    version = f"layout-v2-{target}-{overlap}"
    section = ""

    def groups():
        nonlocal section
        parent = 0
        for unit in units:
            kind = unit.structure.get("kind")
            if kind == "heading":
                parent += 1
                section = unit.text[:160]
            loc = unit.locator
            yield (
                (
                    parent,
                    section,
                    loc.get("page"),
                    loc.get("table"),
                    loc.get("sheet"),
                    kind == "table",
                ),
                unit,
            )

    for key, group in groupby(groups(), lambda row: row[0]):
        rows = [u for _, u in group]
        if key[-1]:
            header = rows[0].structure["cells"]
            if sum(len(v) + 2 for v in header) * len(rows) > 2000000:
                raise ParseRejected("EXTRACTION_LIMIT")
            rows = [
                rows[0],
                *(
                    Unit(
                        " | ".join(
                            f"{header[i] if i < len(header) else i + 1}: {cell}"
                            for i, cell in enumerate(row.structure["cells"])
                        ),
                        row.locator,
                    )
                    for row in rows[1:]
                ),
            ]
        for chunk in chunk_units(
            rows,
            tokenizer,
            did,
            generation,
            filename,
            mime,
            sha,
            target=target,
            overlap=overlap,
        ):
            i = len(output)
            if i >= MAX_CHUNKS:
                raise ParseRejected("CHUNKING_LIMIT")
            metadata = {
                **chunk.metadata,
                "chunking_version": version,
                "parent": key[0],
                "section": key[1],
                "table": key[-1],
            }
            output.append(
                Chunk(
                    uuid5(did, f"{generation}:{version}:{i}"),
                    i,
                    chunk.text,
                    chunk.token_count,
                    chunk.locator,
                    metadata,
                )
            )
    return output


def configured_chunks(*args):
    import os

    if os.getenv("WS_CHUNKING", "source-offsets-v1") == "layout-v2":
        return structured_chunks(
            *args,
            target=int(os.getenv("WS_CHUNK_TARGET", "384")),
            overlap=int(os.getenv("WS_CHUNK_OVERLAP", "48")),
        )
    return chunk_units(*args)
