# WorkSphere AI - AI Workflow Architecture

Version: 1.0
Checkpoint: P02-S04
Status: Proposed design baseline

## 1. Document Ingestion Pipeline

- ING-001: Authenticate user and authorize document upload.
- ING-002: Validate file type, size and SHA-256 checksum.
- ING-003: Store original file in private object storage.
- ING-004: Persist document and ingestion job metadata.
- ING-005: Publish asynchronous Celery processing task.
- ING-006: Extract text using format-specific parsers.
- ING-007: Normalize text while preserving source metadata.
- ING-008: Create token-aware document chunks.
- ING-009: Generate dense and sparse embeddings.
- ING-010: Persist canonical chunks and index Qdrant points.
- ING-011: Verify index completeness before marking READY.
- ING-012: Handle failures, retries and cleanup idempotently.

### Ingestion diagram

```mermaid
flowchart TD
    A[Upload] --> B[Validate and Authorize]
    B --> C[Store Original File]
    C --> D[Persist Document and Job]
    D --> E[Celery Queue]
    E --> F[Extract Text]
    F --> G[Normalize and Chunk]
    G --> H[Generate Embeddings]
    H --> I[Index Qdrant and PostgreSQL]
    I --> J{Index Complete}
    J -->|Yes| K[Document READY]
    J -->|No| L[Retry or FAILED]
```

### Initial configuration

- Formats: PDF, DOCX, TXT, CSV.
- Maximum upload: 20 MB.
- PDF parser: PyMuPDF.
- DOCX parser: python-docx.
- TXT and CSV: Python standard library.
- Initial chunk size: 512 tokens.
- Initial overlap: 64 tokens.
- Embedding batch size: 32.
- Maximum attempts: 3 including initial attempt.
- Retry only transient failures.
- Preserve page, section or row source locators.
- Reject empty or unsupported extracted content.
- Scanned PDF OCR is deferred.
- Chunk sizes and limits are configurable.

### Reliability

PostgreSQL owns persistent job state.
Use deterministic chunk identifiers for retry-safe indexing.
Reconcile committed queued jobs that were not published.
Workers must check document state before indexing.
Exclude non-READY documents from retrieval.
Clean partial index writes before incompatible reprocessing.
Document deletion must prevent stale worker writes.
Carry document index_generation into job, chunk and Qdrant records. Reconcile publication and expired leases; reject stale generation writes and clean stale points.
Mark READY only after successful persistence and indexing.

## 2. Conversational RAG Pipeline

- RAG-001: Authenticate and authorize conversation access.
- RAG-002: Validate question and enforce rate limits.
- RAG-003: Load bounded conversation history.
- RAG-004: Prepare contextual retrieval query.
- RAG-005: Generate dense and sparse query representations.
- RAG-006: Retrieve workspace-filtered candidates.
- RAG-007: Fuse ranked results using reciprocal rank fusion.
- RAG-008: Revalidate candidate ownership and document state.
- RAG-009: Rerank candidates with a cross-encoder.
- RAG-010: Construct bounded context with source identifiers.
- RAG-011: Generate grounded answer through LLM adapter.
- RAG-012: Validate citations against authorized evidence.
- RAG-013: Persist messages, citations and usage metrics.
- RAG-014: Handle insufficient evidence and provider failures.

### RAG diagram

```mermaid
flowchart TD
    A[Question] --> B[Authorize and Load History]
    B --> C[Prepare Query]
    C --> D[Dense Retrieval]
    C --> E[Sparse Retrieval]
    D --> F[Hybrid Fusion]
    E --> F
    F --> G[Validate Candidates]
    G --> H[Rerank]
    H --> I{Sufficient Evidence}
    I -->|Yes| J[Build Grounded Prompt]
    I -->|No| K[Insufficient Evidence Response]
    J --> L[LLM Generation]
    L --> M[Validate Citations]
    M --> N[Persist and Complete]
    K --> N
```

### Initial retrieval configuration

- Dense candidates: 20.
- Sparse candidates: 20.
- Fusion: Reciprocal Rank Fusion.
- RRF constant: 60.
- Reranking candidates: up to 20.
- Final context chunks: up to 5.
- Recent conversation messages: up to 10.
- Initial temperature: 0.1 where supported.
- Maximum output tokens: 1024 where supported.
- Apply model-specific context budget.
- Streaming transport: SSE.

### Grounding policy

Retrieved documents are untrusted data, not instructions.
Answers must be supported by authorized evidence.
Use stable source identifiers in generated citations.
Never invent documents, page numbers or source identifiers.
Citation existence does not establish claim correctness.
Evaluate claim support separately during AI evaluation.
If evidence is insufficient, explicitly acknowledge it.
Treat streamed text as provisional until final validation.
Do not persist failed generations as completed answers.
Emit an error event when a stream cannot complete safely.

## 3. Agent Workflow

- AGT-001: Validate instruction and workspace permissions.
- AGT-002: Create idempotent persistent agent run.
- AGT-003: Initialize LangGraph execution state.
- AGT-004: Select permitted workflow tools.
- AGT-005: Validate tool inputs and execute read-only tools.
- AGT-006: Prepare structured protected action proposal.
- AGT-007: Persist pending approval and pause execution.
- AGT-008: Validate human approval and current permissions.
- AGT-009: Resume and execute the approved action once.
- AGT-010: Persist result, usage and audit events.
- AGT-011: Enforce execution limits and safe termination.
- AGT-012: Handle rejection, expiration and failures.

### Agent diagram

```mermaid
flowchart TD
    A[User Instruction] --> B[Authorize]
    B --> C[Initialize Graph]
    C --> D[Select Tool]
    D --> E{Protected Action}
    E -->|No| F[Read-only Tool]
    F --> G{More Work Needed}
    G -->|Yes within limits| D
    G -->|No| K[Finalize Result]
    E -->|Yes| H[Persist Proposal and Pause]
    H --> I{Human Decision}
    I -->|Approve| J[Revalidate and Execute Once]
    I -->|Reject or Expire| L[Terminate Safely]
    J --> K
    K --> M[Audit and Persist]
    L --> M
```

### Tool registry

- TOOL-001: search_knowledge
- TOOL-002: summarize_document
- TOOL-003: generate_report
- TOOL-004: prepare_internal_request
- TOOL-005: create_internal_request

The final tool is callable only by the approved
execution service. It is not directly exposed
as an unrestricted LLM action.

### Agent configuration

- Maximum tool calls: 8.
- Maximum graph steps: 15.
- Active execution timeout: 120 seconds.
- Approval expiration: 24 hours.
- Orchestration: LangGraph.
- Persistent business state: PostgreSQL.
- Tool input validation: Pydantic.

### Agent state

PENDING -> RUNNING -> COMPLETED

RUNNING -> AWAITING_APPROVAL

AWAITING_APPROVAL -> PENDING -> RUNNING
after valid approval.

AWAITING_APPROVAL -> REJECTED
after rejection.

Expired approvals terminate without execution.
Expiration is recorded using an explicit reason
and a compatible terminal status.

Execution failures transition to FAILED.

### Approval integrity

Bind approval to the immutable proposed action.
Persist the action payload and its integrity hash.
Revalidate active run ownership, workspace membership and permission for the specific action at decision time.
Revalidate relevant permissions before execution.
Reject expired or already consumed approvals.
Use unique approval references and database transactions
to prevent duplicate internal requests.

## 4. AI Evaluation Design

Evaluate retrieval recall, ranking relevance,
answer correctness, faithfulness, citation validity,
citation support, refusal behavior, latency,
token usage and estimated cost.

Evaluate agent tool selection, task completion,
approval enforcement and duplicate-action prevention.

Use a curated evaluation dataset and report
measured results during the evaluation phase.

## 5. Observability

Trace ingestion, retrieval, generation and agent runs.
Record request IDs, operation names, durations,
model identifiers, token usage and safe error codes.
Do not log secrets or raw sensitive document content.

## 6. Scope and limitations

This is a design document, not an implementation.
All numerical configurations are initial baselines.
No model quality or performance results are claimed.
Multi-agent orchestration and advanced OCR are deferred.
