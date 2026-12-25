# Phase 9 — retrieval foundation (P09-S01–03)

**Existing baseline:** Phase 8 general chat, PostgreSQL source of truth, Qdrant named
dense and sparse vectors. No new database migration, dependency, model, paid provider,
collection or ingestion change. No new chat behavior yet.

## Search pipeline

1. Authenticated member, Redis user limit 30 requests/60 seconds.
2. Check active account and membership. Snapshot up to 500 READY documents and their
   index generations; explicit scope error above that limit.
3. Validate query length (2,000 characters and 256 tokenizer tokens for nonempty scopes).
4. For each requested branch, use local BGE-small-en-v1.5 query embeddings (384
   dimensions, cosine) or local BM25 sparse query weights (collection IDF).
5. Query the existing index with workspace, embedding version and exact
   document/generation pair filter. Limit per branch = min(60, max(20, 3*limit)).
6. Reject malformed, duplicate, stale and mismatched Qdrant hits. Inside a short
   transaction check account and membership again, join authoritative PostgreSQL
   chunks/documents, and snapshot text and source locator before commit.
7. For hybrid mode, use RRF: sum of 1/(60+rank), for ranks starting at 1.
   Ties are resolved by chunk UUID. Recompute ranks after relational filtering.
8. Return at most requested limit. No LLM invocation. No index mutations.

## API-RAG-001

POST /api/v1/workspaces/{wid}/search (existing planned operation; Bearer required).
JSON: {"query":"Which day is team lunch?","limit":5,"mode":"hybrid"}.
Mode is optional (default hybrid). Dense/sparse modes are diagnostics. The response
contains mode, score_kind, count, limit, latency_ms and ranked items:
chunk_id, document_id, filename, chunk_index, source_locator, text, rank, score,
dense_rank, sparse_rank, dense_score, sparse_score. Unmatched branch fields are null.
Scores are rank signals, not probabilities. No answer or fabricated citation.
401 unauthenticated, 404 unavailable workspace, 422 invalid query,
409 excessive scope, 429 rate limit, 503 dependency failure. Empty authorized scope
returns an empty list. No silent fallback on dependency outage.

## Boundaries and limitations

The shared index's IDF statistics may depend on corpus-wide frequencies; only authorized
passages are returned. This is not strict tenant-specific scoring. Filtering and database
revalidation establish access at read time, not ongoing control of previously returned
data. No reranking, evidence adequacy threshold, prompt assembly, citations, or UI
integration until P09-S04–06. Dense search may return low-relevance passages.
Local models require the API host's local-only cache; worker cache may be different.
Tests with deterministic embeddings and embedded Qdrant do not replace live server
verification with actual BGE/BM25. Do not expose retrieved private content in logs or
screenshots. No cloud inference for search.

## Tests

Run from backend: python -m pytest -v tests/test_phase9_dense.py tests/test_phase9_sparse.py tests/test_phase9_fusion.py
For PostgreSQL tests enable WORKSPHERE_RUN_DB_TESTS=1 as in prior phases and run
tests/test_phase9_postgres.py. Integration tests use a disposable DB and local Qdrant,
never delete user workspace records. Run scripts/verify_phase9_retrieval.ps1 from root
and scripts/phase9_search.py live with the synthetic policy workspace.
