# WorkSphere AI - System Architecture

Version: 1.0
Checkpoint: P02-S01
Status: Proposed design baseline

## 1. Architecture Style

Modular monolith with asynchronous background workers.

The frontend, API, worker processes and infrastructure
services are independently deployable components.

Microservices and Kubernetes are deferred.

## 2. Logical Components

- ARC-001: Next.js frontend
- ARC-002: FastAPI application
- ARC-003: Authentication and authorization module
- ARC-004: Workspace management module
- ARC-005: Document management module
- ARC-006: Document ingestion pipeline
- ARC-007: Conversation management module
- ARC-008: Provider-independent LLM service
- ARC-009: RAG retrieval and generation engine
- ARC-010: LangGraph agent orchestration
- ARC-011: Usage and audit module
- ARC-012: PostgreSQL relational database
- ARC-013: Qdrant vector database
- ARC-014: Redis cache and message broker
- ARC-015: Celery background workers
- ARC-016: S3-compatible object storage
- ARC-017: Langfuse observability
- ARC-018: Testing and CI/CD infrastructure

## 3. High-Level Architecture

```mermaid
flowchart TD
    U[Admin and Member] --> FE[Next.js Frontend]
    FE -->|HTTPS REST SSE| API[FastAPI Backend]

    API --> AUTH[Authentication and RBAC]
    API --> WS[Workspace Management]
    API --> DOC[Document Management]
    API --> CHAT[Conversation Service]
    API --> AGT[LangGraph Agent]
    API --> OBS[Usage and Audit]

    AUTH --> PG[(PostgreSQL)]
    WS --> PG
    DOC --> PG
    DOC --> S3[(Object Storage)]
    DOC --> REDIS[(Redis)]
    REDIS --> WORKER[Celery Worker]

    WORKER --> PARSE[Parse and Chunk]
    WORKER --> S3
    WORKER --> PG
    PARSE --> EMB[Embedding Service]
    EMB --> QD[(Qdrant)]

    CHAT --> PG
    CHAT --> RAG[RAG Engine]
    RAG --> EMB
    RAG --> QD
    RAG --> RR[Reranker]
    RR --> LLM[LLM Provider]

    AGT --> RAG
    AGT --> LLM
    AGT --> APPROVAL[Human Approval]
    APPROVAL --> PG

    API --> REDIS
    OBS --> PG
    RAG --> LF[Langfuse]
    AGT --> LF
    LLM --> LF
```

## 4. Backend Layering

```mermaid
flowchart TD
    ROUTES[API Routes] --> DEPS[Auth and Validation]
    DEPS --> SERVICES[Business Services]
    SERVICES --> REPO[Repositories]
    SERVICES --> AI[AI Provider Adapters]
    SERVICES --> JOBS[Job and Storage Adapters]
    REPO --> PG[(PostgreSQL)]
    AI --> LLM[LLM Provider]
    AI --> QD[(Qdrant)]
    JOBS --> REDIS[(Redis)]
    JOBS --> S3[(Object Storage)]
```

## 5. Component Responsibilities

Frontend:
- Responsive user interface
- Session management
- Document and conversation interfaces
- Streaming response rendering
- Human approval interface

Backend:
- Authentication and authorization
- Request validation
- Business logic and API contracts
- Workspace isolation
- Database transaction management

Workers:
- Document parsing
- Text preprocessing and chunking
- Embedding generation
- Vector indexing
- Controlled retries and failure reporting

AI layer:
- Provider-independent LLM interface
- Dense and sparse retrieval
- Hybrid retrieval and reranking
- Citation-grounded generation
- Structured outputs
- Controlled agent tool execution

## 6. Communication Protocols

- Browser to backend: HTTPS REST API
- AI response streaming: Server-Sent Events
- API to workers: Redis message broker
- Relational storage: PostgreSQL protocol
- Vector search: Qdrant client API
- Object storage: S3-compatible API
- External AI provider: HTTPS

## 7. Data Ownership

PostgreSQL:
Canonical users, workspaces, documents, chunks,
conversations, jobs, approvals and audit records.

Qdrant:
Derived searchable dense and sparse vector index.

Redis:
Transient caching and background job messaging.

Object storage:
Original uploaded document files.

Langfuse:
AI execution traces and observability metadata.

## 8. Architectural Principles

- Explicit workspace isolation
- Server-side authorization
- Dependency injection
- Separation of concerns
- Provider-independent AI interfaces
- Bounded retries and timeouts
- Idempotent background processing
- No autonomous unauthorized state changes
- Structured logging and traceability
- Configuration through environment variables

## 9. Deployment Model

Local development:
Docker Compose infrastructure with frontend,
backend and worker development processes.

Production:
Containerized frontend, API and worker services
with persistent storage, HTTPS and health checks.

Exact deployment provider and dependency versions
will be finalized in subsequent checkpoints.

## 10. Scope Protection

All approved functional requirements remain in scope.
The 21 deferred features remain in FUTURE_BACKLOG.md.

No implementation or benchmark result is claimed
by this architecture design.
