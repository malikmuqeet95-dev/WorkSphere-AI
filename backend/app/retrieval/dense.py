"""Encode a question in the existing BGE passage-vector space."""

import math

from app.ingestion.embeddings import DIMENSION, ModelUnavailable, get_encoder
from app.ingestion.vectors import DENSE
from app.retrieval.common import check_token_budget, query_points


def dense_vector(query, encoder=None):
    encoder = encoder if encoder is not None else get_encoder()
    check_token_budget(encoder, query)
    try:
        # BGE v1.5 supports query encoding without a hand-added instruction.
        (array,) = list(encoder.dense.query_embed(query, batch_size=1))
        vector = [float(v) for v in array.tolist()]
        if (
            len(vector) != DIMENSION
            or not all(map(math.isfinite, vector))
            or not any(vector)
        ):
            raise ValueError
        return vector
    except Exception:
        raise ModelUnavailable("Dense query embedding unavailable") from None


def retrieve_dense(index, wid, ready, query, limit, encoder=None):
    if not ready:
        return []
    vector = dense_vector(query, encoder)
    return query_points(index, wid, ready, vector, DENSE, limit)
