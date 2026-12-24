"""Local CPU-only model adapter. Prewarm the persistent model cache explicitly."""

import math
from functools import lru_cache

DENSE_MODEL = "BAAI/bge-small-en-v1.5"
SPARSE_MODEL = "Qdrant/bm25"
DIMENSION = 384
BATCH_SIZE = 32
EMBEDDING_VERSION = "bge-small-en-v1.5-bm25-fastembed-0.7.4-v1"


class ModelUnavailable(Exception):
    pass


class Encoder:
    def __init__(self, *, download=False):
        from fastembed import SparseTextEmbedding, TextEmbedding
        from tokenizers import Tokenizer

        try:
            common = {"threads": 2, "local_files_only": not download}
            self.dense = TextEmbedding(DENSE_MODEL, **common)
            self.sparse = SparseTextEmbedding(
                SPARSE_MODEL, language="english", avg_len=256.0, **common
            )
            # Clone the exact installed BGE tokenizer, without model truncation.
            self.tokenizer = Tokenizer.from_str(self.dense.model.tokenizer.to_str())
            self.tokenizer.no_truncation()
            self.tokenizer.no_padding()
        except Exception:
            raise ModelUnavailable("Local embedding model/cache unavailable") from None

    def encode(self, texts):
        try:
            dense = list(self.dense.passage_embed(texts, batch_size=BATCH_SIZE))
            sparse = list(self.sparse.embed(texts, batch_size=BATCH_SIZE))
            if len(dense) != len(texts) or len(sparse) != len(texts):
                raise ValueError("Embedding count mismatch")
            result = []
            for d, s in zip(dense, sparse, strict=True):
                values = [float(v) for v in d.tolist()]
                indices = [int(v) for v in s.indices.tolist()]
                weights = [float(v) for v in s.values.tolist()]
                if (
                    len(values) != DIMENSION
                    or not all(map(math.isfinite, values))
                    or not any(values)
                    or len(indices) != len(weights)
                    or len(set(indices)) != len(indices)
                    or any(i < 0 or i > 4294967295 for i in indices)
                    or not all(map(math.isfinite, weights))
                ):
                    raise ValueError("Invalid embedding")
                result.append((values, indices, weights))
            return result
        except Exception:
            raise ModelUnavailable("Local embedding generation unavailable") from None


@lru_cache(maxsize=1)
def get_encoder():
    return Encoder()


def main():
    encoder = Encoder(download=True)
    dense, indices, _ = encoder.encode(["WorkSphere sample policy"])[0]
    print(f"[PASS] Local dense embedding dimension: {len(dense)}")
    print(f"[PASS] Local BM25 sparse indices: {len(indices)}")
    assert indices
    del encoder
    cached = Encoder()
    cached_dense, cached_indices, _ = cached.encode(["WorkSphere sample policy"])[0]
    assert len(cached_dense) == DIMENSION and cached_indices
    print("[PASS] Embedding inference using local-only cache")
    print("[PASS] Embedding model cache prepared")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit(
            "[FAIL] Cannot prepare embedding model cache; check network/disk."
        ) from None
