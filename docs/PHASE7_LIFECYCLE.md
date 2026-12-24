# Phase 7 Steps 4–6 — Complete ingestion

This document supersedes the interim status behavior in PHASE7_PARSE_STAGE.md.
The first three checkpoints stay intact. No database migration, paid provider, or new
database tables are required. Use the existing PostgreSQL, authenticated Redis,
Qdrant and private SeaweedFS services plus one Linux Celery worker.

## P07-S04 — Source-aware preprocessing
Normalize Unicode to NFC, remove control characters, collapse whitespace, retain punctuation,
and tokenize with the actual BGE tokenizer (not whitespace counting). Maximum 510 content
tokens + 2 model special tokens; 64-token overlap, bounded at 6000 chunks.
Stable UUID5 identifiers derive from document ID, generation, algorithm version and chunk index.
Each chunk stores filename, content hash, source unit locators and normalized character offsets.

## P07-S05 — Local embeddings
CPU FastEmbed 0.7.4, BAAI/bge-small-en-v1.5 384-dimensional dense vectors, Qdrant/bm25
English sparse vectors; batch 32. Qdrant client 1.13.3 matches the existing Qdrant 1.13.4 server.
Collection worksphere_documents by default; dense cosine and sparse IDF are named vectors.
Workspace, document, generation and embedding version in payload; no raw chunk text there.
Prewarm the model cache in the worker container before starting the worker:
docker compose -f docker-compose.yml -f docker-compose.phase7.yml run --rm --no-deps ingestion-worker python -m app.ingestion.embeddings
A persistent model-cache volume avoids downloading weights on every restart.
No API key or per-request model fee; initial model download needs internet.
The model identifiers and package versions are pinned, not a Hugging Face snapshot hash.
Do not delete or replace an incompatible Qdrant collection; report the schema conflict.

## P07-S06 — Durable lifecycle
SQL is the source of truth. QUEUED/PENDING -> RUNNING/PROCESSING -> SUCCEEDED/READY.
READY requires all current-generation PostgreSQL chunks and exact matching scoped Qdrant IDs.
Worker leases and generation fences prevent stale workers writing after retry/deletion.
Transient errors: at most 3 claims per job, automatic requeue and recovery. Parser rejection
is terminal and requires a corrected replacement. Manual retry creates a new generation.
A scheduled 30-second reconciliation sweep republished unpublished/stale jobs (15-minute
publication cutoff), recovers expired leases (30 minutes), and completes DELETING intents.
Celery has 14-minute soft / 15-minute hard task limits. Keep a single worker with embedded beat.
No Celery result backend: the job API reads SQL. GET /workspaces/{wid}/jobs is admin-only;
GET /workspaces/{wid}/jobs/{jid} requires membership. The client polls in-flight states.

Deletion removes only the selected DELETING document's S3 prefix, all generations of
Qdrant vectors, ingestion jobs and chunk/document rows. Existing citation snapshots are
preserved but invalidated, and an audit event is recorded. Until cleanup succeeds, status
remains DELETING and the reconciler retries. No broad bucket/collection deletion.
Unregistered object prefixes older than 24 hours can be reviewed with
scripts/phase7_orphan_audit.py; this command only reports candidates. Automatic removal of
unregistered orphan prefixes is deliberately deferred to a separately approved maintenance
process because an upload's database transaction can have an uncertain outcome.

Crash boundaries remain across PostgreSQL, Qdrant and S3; retries and generation checks
make the process recoverable, not a distributed ACID transaction. Retrieval must always
validate current READY state and generation in SQL, in addition to workspace-scoped
Qdrant filters. Never use unverified partial vectors to answer questions.
No OCR, model training, chat generation, or production distributed-worker scaling here.
