"""Local deterministic test fixtures; real model download is a separate check."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from qdrant_client import QdrantClient, models
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace

from app.ingestion.chunking import chunk_units, normalize
from app.ingestion.embeddings import DIMENSION
from app.ingestion.parsers import ParseRejected, Unit
from app.ingestion.vectors import IndexUnavailable, VectorIndex, document_filter


def tokenizer():
    t = Tokenizer(WordLevel({"[UNK]": 0, "word": 1}, unk_token="[UNK]"))
    t.pre_tokenizer = Whitespace()
    return t


def chunks(units, did=None, generation=1, target=510, overlap=64):
    return chunk_units(
        units,
        tokenizer(),
        did or uuid4(),
        generation,
        "x.txt",
        "text/plain",
        "a" * 64,
        target=target,
        overlap=overlap,
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("  Hello\n World\t!", "Hello World !"),
        ("cafe\u0301", "café"),
        ("12.5% - OK", "12.5% - OK"),
    ],
)
def test_normalization(value, expected):
    assert normalize(value) == expected


def test_chunk_overlap_and_limit():
    result = chunks([Unit(" ".join(["word"] * 1600), {"page": 1})])
    assert len(result) == 4
    assert result[0].token_count == 510
    assert result[1].metadata["normalized_char_start"] == (510 - 64) * 5
    assert all(0 < c.token_count <= 510 for c in result)


def test_chunk_cross_source_locators():
    result = chunks(
        [Unit("word word", {"line": 1}), Unit("word word", {"line": 2})],
        target=3,
        overlap=1,
    )
    assert result[0].locator == {"start": {"line": 1}, "end": {"line": 2}}
    assert result[0].metadata["source_units"] == [{"line": 1}, {"line": 2}]
    assert result[1].locator["end"] == {"line": 2}


def test_chunk_identifiers_stable_and_generation_scoped():
    did = uuid4()
    data = [Unit("word", {"row": 1})]
    assert chunks(data, did)[0].id == chunks(data, did)[0].id
    assert chunks(data, did, 2)[0].id != chunks(data, did, 1)[0].id


def test_chunk_empty_rejected():
    with pytest.raises(ParseRejected):
        chunks([Unit(" \n ", {"page": 1})])


@pytest.mark.parametrize(("size", "overlap"), [(0, 0), (511, 1), (20, 20), (20, -1)])
def test_invalid_chunk_settings(size, overlap):
    with pytest.raises(ValueError):
        chunks([Unit("word", {"page": 1})], target=size, overlap=overlap)


@pytest.fixture
def index():
    client = QdrantClient(":memory:")
    adapter = VectorIndex(client, "phase7-test")
    adapter.ensure()
    yield adapter
    client.close()


def test_named_vectors_and_scope(index):
    wid, wid2, did, did2 = uuid4(), uuid4(), uuid4(), uuid4()
    a = chunks([Unit("word", {"page": 1})], did)
    b = chunks([Unit("word", {"page": 1})], did2)
    vector = [([1.0] + [0.0] * (DIMENSION - 1), [7], [0.5])]
    index.write(wid, did, 1, a, vector)
    index.write(wid2, did2, 1, b, vector)
    index.verify(wid, did, 1, [a[0].id])
    index.verify(wid2, did2, 1, [b[0].id])
    points, _ = index.client.scroll(
        index.collection, scroll_filter=document_filter(wid, did), with_vectors=True
    )
    assert len(points) == 1
    assert set(points[0].vector) == {"dense", "sparse"}
    assert "text" not in points[0].payload
    index.delete_document(wid, did)
    assert index.count(wid, did) == 0
    assert index.count(wid2, did2) == 1


def test_vector_generation_check(index):
    wid, did = uuid4(), uuid4()
    a = chunks([Unit("word", {"page": 1})], did)
    index.write(wid, did, 1, a, [([1.0] * DIMENSION, [9], [1.0])])
    with pytest.raises(IndexUnavailable):
        index.verify(wid, did, 2, [a[0].id])


def test_incompatible_collection_not_replaced():
    client = QdrantClient(":memory:")
    client.create_collection(
        "incompatible",
        vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE),
    )
    with pytest.raises(IndexUnavailable):
        VectorIndex(client, "incompatible").ensure()
    assert client.get_collection("incompatible").config.params.vectors.size == 3


def test_safe_job_view():
    from datetime import UTC, datetime

    from app.api.v1.endpoints.jobs import view

    job = SimpleNamespace(
        id=uuid4(),
        document_id=uuid4(),
        status="FAILED",
        attempt_count=3,
        index_generation=1,
        created_at=datetime.now(UTC),
        started_at=None,
        finished_at=datetime.now(UTC),
        published_at=None,
        error_code="db://secret@localhost",
        error_message="private",
        lease_token=uuid4(),
    )
    result = view(job).model_dump()
    assert result["error_code"] == "INGESTION_ERROR"
    assert "lease_token" not in result
    assert "private" not in result["error_message"]


def test_storage_prefix_rejects_broad_deletion():
    from app.ingestion.storage import ObjectStore, StorageUnavailable

    store = ObjectStore(SimpleNamespace(), "test")
    for prefix in (
        "workspaces/",
        "workspaces/not-a-uuid/documents/",
        f"workspaces/{uuid4()}/documents/",
    ):
        with pytest.raises(StorageUnavailable):
            store.delete_prefix(prefix)


def test_empty_sparse_vector_for_stopword_only_content(index):
    wid, did = uuid4(), uuid4()
    a = chunks([Unit("word", {"page": 1})], did)
    index.write(wid, did, 1, a, [([1.0] * DIMENSION, [], [])])
    index.verify(wid, did, 1, [a[0].id])
