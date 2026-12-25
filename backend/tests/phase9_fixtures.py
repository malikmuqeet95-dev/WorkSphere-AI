from types import SimpleNamespace
from uuid import uuid4

import numpy as np
from qdrant_client import QdrantClient

from app.ingestion.embeddings import DIMENSION
from app.ingestion.vectors import VectorIndex


def axis(x=1.0, y=0.0):
    return [x, y] + [0.0] * (DIMENSION - 2)


def fake_encoder(dense=None, indices=(7,), weights=(1.0,)):
    if dense is None:
        dense = axis()
    return SimpleNamespace(
        tokenizer=SimpleNamespace(
            encode=lambda q, **kw: SimpleNamespace(ids=q.split())
        ),
        dense=SimpleNamespace(query_embed=lambda *a, **kw: iter([np.array(dense)])),
        sparse=SimpleNamespace(
            query_embed=lambda *a, **kw: iter(
                [SimpleNamespace(indices=np.array(indices), values=np.array(weights))]
            )
        ),
    )


def memory_index():
    index = VectorIndex(QdrantClient(":memory:"), "test_search")
    index.ensure()
    return index


def point(index, wid, did, gen=1, *, cid=None, dense=None, terms=(7,), weights=(1.0,)):
    cid = cid or uuid4()
    index.write(
        wid,
        did,
        gen,
        [SimpleNamespace(id=cid, index=0)],
        [(axis() if dense is None else dense, list(terms), list(weights))],
    )
    return cid
