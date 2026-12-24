"""Qdrant named dense/sparse vectors; no document text in payloads."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from qdrant_client import QdrantClient, models

from app.core.config import PROJECT_ROOT
from app.ingestion.embeddings import DIMENSION, EMBEDDING_VERSION

DENSE = "dense"
SPARSE = "sparse"


class IndexUnavailable(Exception):
    pass


class VectorSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8-sig",
        extra="ignore",
        hide_input_in_errors=True,
    )
    qdrant_url: str = "http://127.0.0.1:6333"
    qdrant_collection: str = "worksphere_documents"
    qdrant_api_key: SecretStr


@lru_cache
def vector_settings():
    return VectorSettings()


def document_filter(wid, did):
    return models.Filter(
        must=[
            models.FieldCondition(
                key="workspace_id", match=models.MatchValue(value=str(wid))
            ),
            models.FieldCondition(
                key="document_id", match=models.MatchValue(value=str(did))
            ),
        ]
    )


class VectorIndex:
    def __init__(self, client=None, collection=None):
        if client is not None:
            self.client, self.collection = client, collection
        else:
            settings = vector_settings()
            self.client = QdrantClient(
                url=settings.qdrant_url,
                api_key=settings.qdrant_api_key.get_secret_value(),
                timeout=30,
                prefer_grpc=False,
            )
            self.collection = settings.qdrant_collection

    def ensure(self):
        try:
            if not self.client.collection_exists(self.collection):
                self.client.create_collection(
                    self.collection,
                    vectors_config={
                        DENSE: models.VectorParams(
                            size=DIMENSION, distance=models.Distance.COSINE
                        )
                    },
                    sparse_vectors_config={
                        SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)
                    },
                )
            params = self.client.get_collection(self.collection).config.params
            if (
                not isinstance(params.vectors, dict)
                or set(params.vectors) != {DENSE}
                or params.vectors[DENSE].size != DIMENSION
                or params.vectors[DENSE].distance != models.Distance.COSINE
                or not params.sparse_vectors
                or set(params.sparse_vectors) != {SPARSE}
                or params.sparse_vectors[SPARSE].modifier != models.Modifier.IDF
            ):
                raise ValueError("Incompatible collection")
            for key, schema in (
                ("workspace_id", models.PayloadSchemaType.KEYWORD),
                ("document_id", models.PayloadSchemaType.KEYWORD),
                ("index_generation", models.PayloadSchemaType.INTEGER),
            ):
                self.client.create_payload_index(
                    self.collection, key, schema, wait=True
                )
        except Exception:
            raise IndexUnavailable(
                "Vector collection unavailable or incompatible"
            ) from None

    def delete_document(self, wid, did):
        try:
            if not self.client.collection_exists(self.collection):
                return
            self.client.delete(
                self.collection,
                models.FilterSelector(filter=document_filter(wid, did)),
                wait=True,
            )
            if self.count(wid, did):
                raise ValueError("Vector deletion incomplete")
        except Exception:
            raise IndexUnavailable("Scoped vector deletion failed") from None

    def count(self, wid, did):
        try:
            if not self.client.collection_exists(self.collection):
                return 0
            return self.client.count(
                self.collection, count_filter=document_filter(wid, did), exact=True
            ).count
        except Exception:
            raise IndexUnavailable("Vector count unavailable") from None

    def write(self, wid, did, generation, chunks, vectors):
        if len(chunks) != len(vectors):
            raise IndexUnavailable("Vector count mismatch")
        try:
            points = []
            for chunk, (dense, indices, weights) in zip(chunks, vectors, strict=True):
                points.append(
                    models.PointStruct(
                        id=str(chunk.id),
                        vector={
                            DENSE: dense,
                            SPARSE: models.SparseVector(
                                indices=indices, values=weights
                            ),
                        },
                        payload={
                            "workspace_id": str(wid),
                            "document_id": str(did),
                            "chunk_id": str(chunk.id),
                            "index_generation": generation,
                            "embedding_version": EMBEDDING_VERSION,
                            "chunk_index": chunk.index,
                        },
                    )
                )
            if points:
                self.client.upsert(self.collection, points, wait=True)
        except Exception:
            raise IndexUnavailable("Vector write failed") from None

    def verify(self, wid, did, generation, ids):
        """Compare the complete scoped point ID set and payload, not only count."""
        try:
            expected = {str(i) for i in ids}
            found, offset = set(), None
            while True:
                points, offset = self.client.scroll(
                    self.collection,
                    scroll_filter=document_filter(wid, did),
                    limit=128,
                    offset=offset,
                    with_payload=True,
                    with_vectors=False,
                )
                for p in points:
                    payload = p.payload or {}
                    if (
                        str(p.id) not in expected
                        or payload.get("chunk_id") != str(p.id)
                        or payload.get("index_generation") != generation
                        or payload.get("embedding_version") != EMBEDDING_VERSION
                    ):
                        raise ValueError("Index identity mismatch")
                    found.add(str(p.id))
                if offset is None:
                    break
            if found != expected:
                raise ValueError("Vector IDs mismatch")
        except Exception:
            raise IndexUnavailable("Vector verification failed") from None
