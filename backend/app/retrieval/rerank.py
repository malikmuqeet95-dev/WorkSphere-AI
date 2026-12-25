"""Local CPU cross-encoder; only already-authorized passages may enter."""

import math
from dataclasses import dataclass
from functools import lru_cache
from threading import Lock

from app.ingestion.embeddings import ModelUnavailable
from app.schemas.phase9 import Passage

MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
MAX_RERANK = 20
MAX_PASSAGE_CHARS = 2000
PRIMARY_MIN_SCORE = 0.0
# Provisional fallback for this model, based on the small Phase 9 calibration fixture.
# A raw relevance logit does not establish answerability or factual entailment.
MIN_SCORE = -8.79
_inference = Lock()


@lru_cache(maxsize=1)
def get_reranker():
    return load_reranker(download=False)


def load_reranker(*, download):
    try:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        return TextCrossEncoder(MODEL, threads=2, local_files_only=not download)
    except Exception:
        raise ModelUnavailable("Local cross-encoder unavailable") from None


@dataclass(frozen=True)
class Reranked:
    passage: Passage
    score: float


def rerank(question, passages, *, encoder=None):
    if not passages:
        return []
    if len(passages) > MAX_RERANK:
        raise ValueError("Reranking candidate limit exceeded")
    if len({p.chunk_id for p in passages}) != len(passages):
        raise ValueError("Duplicate reranking candidates")
    model = encoder if encoder is not None else get_reranker()
    try:
        with _inference:
            scores = [
                float(score)
                for score in model.rerank(
                    question,
                    [p.text[:MAX_PASSAGE_CHARS] for p in passages],
                    batch_size=8,
                )
            ]
        if len(scores) != len(passages) or not all(map(math.isfinite, scores)):
            raise ValueError
    except Exception:
        raise ModelUnavailable("Cross-encoder inference failed") from None
    ranked = [Reranked(p, score) for p, score in zip(passages, scores, strict=True)]
    return sorted(ranked, key=lambda h: (-h.score, str(h.passage.chunk_id)))
