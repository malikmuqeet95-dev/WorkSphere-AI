"""Strictly verify the shipped synthetic dataset and canonical LF file content."""

import hashlib
import json
from pathlib import Path

from app.evaluation.metrics import contains

ROOT = Path(__file__).resolve().parents[3] / "evaluation"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical_bytes(path):
    # Git on Windows may convert LF to CRLF. Upload the exact canonical LF bytes.
    return path.read_bytes().replace(b"\r\n", b"\n")


def load_dataset(root=ROOT):
    raw = canonical_bytes(root / "dataset.json")
    data = json.loads(raw)
    if data["version"] != "phase11-v1" or not data["documents"]:
        raise ValueError("Unknown dataset")
    corpus = {}
    for name, sha in data["documents"].items():
        if Path(name).name != name or not name.endswith(".txt"):
            raise ValueError("Invalid corpus name")
        content = canonical_bytes(root / "corpus" / name)
        if digest(content) != sha:
            raise ValueError("Corpus digest mismatch")
        corpus[name] = content
    seen = set()
    for q in data["questions"]:
        if (
            q["id"] in seen
            or q["split"] not in {"calibration", "heldout"}
            or not q["question"].strip()
            or not q["reference"].strip()
        ):
            raise ValueError("Invalid evaluation case")
        seen.add(q["id"])
        if set(q["relevant_documents"]) != {f["source"] for f in q["facts"]}:
            raise ValueError("Fact/source mismatch")
        for f in q["facts"]:
            if not f["aliases"] or not any(
                contains(corpus[f["source"]].decode(), a) for a in f["aliases"]
            ):
                raise ValueError("Gold evidence mismatch")
    if not seen:
        raise ValueError("Empty evaluation dataset")
    return data, corpus, digest(raw)
