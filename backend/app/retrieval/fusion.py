"""Transparent reciprocal rank fusion, after relational authorization."""

from dataclasses import dataclass
from uuid import UUID

from app.retrieval.common import Candidate

RRF_K = 60


@dataclass(frozen=True)
class Ranking:
    chunk_id: UUID
    score: float
    dense_rank: int | None
    sparse_rank: int | None
    dense_score: float | None
    sparse_score: float | None


def ranked(hits: list[Candidate]):
    # Preserve branch order, count each chunk at most once.
    out = {}
    for hit in hits:
        if hit.chunk_id not in out:
            out[hit.chunk_id] = (len(out) + 1, hit.score)
    return out


def fuse(dense: list[Candidate], sparse: list[Candidate], mode: str):
    d = ranked(dense) if mode != "sparse" else {}
    s = ranked(sparse) if mode != "dense" else {}
    if mode not in {"dense", "sparse", "hybrid"}:
        raise ValueError("Unknown search mode")
    result = []
    for cid in d.keys() | s.keys():
        dr, ds = d.get(cid, (None, None))
        sr, ss = s.get(cid, (None, None))
        if mode == "hybrid":
            score = (1 / (RRF_K + dr) if dr else 0) + (1 / (RRF_K + sr) if sr else 0)
        else:
            score = ds if mode == "dense" else ss
        result.append(Ranking(cid, score, dr, sr, ds, ss))
    return sorted(result, key=lambda x: (-x.score, str(x.chunk_id)))
