"""BM25 query tokens/weights; IDF is applied by the existing Qdrant index."""

import math

from qdrant_client import models

from app.ingestion.embeddings import ModelUnavailable, get_encoder
from app.ingestion.vectors import SPARSE
from app.retrieval.common import check_token_budget, query_points


def sparse_vector(query, encoder=None):
    encoder = encoder if encoder is not None else get_encoder()
    check_token_budget(encoder, query)
    try:
        (array,) = list(encoder.sparse.query_embed(query, batch_size=1))
        indices = [int(v) for v in array.indices.tolist()]
        weights = [float(v) for v in array.values.tolist()]
        if (
            len(indices) != len(weights)
            or len(set(indices)) != len(indices)
            or any(i < 0 or i > 4294967295 for i in indices)
            or any(not math.isfinite(w) or w <= 0 for w in weights)
        ):
            raise ValueError
        if not indices:
            return None
        ordered = sorted(zip(indices, weights, strict=True))
        return models.SparseVector(
            indices=[i for i, _ in ordered], values=[v for _, v in ordered]
        )
    except Exception:
        raise ModelUnavailable("Sparse query embedding unavailable") from None


def retrieve_sparse(index, wid, ready, query, limit, encoder=None):
    if not ready:
        return []
    vector = sparse_vector(query, encoder)
    if vector is None:
        return []
    return query_points(index, wid, ready, vector, SPARSE, limit)
