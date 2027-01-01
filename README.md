# WorkSphere AI

A full-stack AI workspace for searching organizational knowledge, asking source-grounded questions with citations, and executing controlled, human-approved internal workflows.

Built by Malik Muqeet (`malikmuqeet95-dev`) as a Full-Stack AI Engineering portfolio project.
## Live Demo: 
https://work-sphere-ai-seven.vercel.app

> *Note:* The free Render backend sleeps after 15 minutes of inactivity, so the first request may take \~30–60 seconds to wake up.

## Core Features

* **Workspace & RBAC:** Multi-workspace authentication, team invitations with one-time codes, member roles, and persistent audit logs.
* **Document Ingestion & OCR:** Asynchronous PDF, DOCX, TXT, CSV, PNG/JPEG, and XLSX ingestion with durable processing status via Celery, Redis, and S3-compatible storage.
* **Hybrid RAG & Grounded Chat:** Dense semantic and BM25 sparse retrieval, reciprocal-rank fusion (RRF), cross-encoder reranking, streaming SSE answers, clickable source citations, and explicit insufficient-evidence responses.
* **Automation Studio (v1.3.0):** Build, validate, version, and publish multi-step LangGraph workflows across five bounded roles with seven built-in templates and human-in-the-loop (HITL) approvals.
* **Search & Compare:** Filter documents and versions, inspect chunks, and compare two ready files side-by-side with exportable Markdown/PDF evidence.
* **External Connectors & MCP:** Workspace admins can authorize read-only MCP tools and optional Google Drive, Notion, Slack, Resend, Google Calendar, and GitHub integrations.
* **Evaluation & Observability:** Synthetic evaluation corpus (`evaluation/`), deterministic retrieval and citation metrics, token/cost tracking, and optional Langfuse metadata tracing.
* **CI/CD & Containerization:** GitHub Actions pipeline (`.github/workflows/ci.yml`) running Ruff lint/format, Alembic migrations, `pytest` (≥80% coverage), Next.js lint/tests/build, and production Linux Docker image builds.

## What It Does

* Enforces workspace membership and role-based access control on the server for all documents, chats, and workflows.
* Processes uploaded documents asynchronously, tracks job lifecycles, extracts text/tables/OCR locally, and indexes embeddings in Qdrant.
* Answers user questions using source-grounded retrieval with clickable citations, explicitly refusing when evidence is insufficient.
* Generates document summaries, structured business reports, and side-by-side file comparisons exportable as Markdown or PDF.
* Orchestrates multi-step LangGraph workflows where protected actions and internal requests require explicit human approval before execution.
* Runs reproducible evaluations with token/cost accounting and metadata-only Langfuse tracing.
* Deploys via containerized Docker services or split free-tier cloud hosting (Vercel, Render, Neon, Upstash, Qdrant Cloud).


## Architecture

```mermaid
flowchart LR
  U[Browser] --> G[Caddy Gateway / Vercel Edge]
  G --> F[Next.js Frontend]
  G --> A[FastAPI API]
  F -->|HTTPS API + SSE| A
  A --> P[(PostgreSQL / Neon)]
  A --> R[(Redis / Upstash)]
  A --> S[(SeaweedFS S3)]
  A --> Q[(Qdrant Vector DB)]
  R --> W[Celery Ingestion Worker]
  W --> S
  W --> P
  W --> Q
  A --> E[Local Embeddings & Reranker]
  E --> Q
  A --> L[Groq LLM / Optional Ollama]
  A --> H[LangGraph & HITL Approval Boundary]
  H --> P
  V[Evaluation Runner] --> A
  V --> T[Optional Langfuse Metadata Traces]
```

| Layer | Technology |
| :--- | :--- |
| **Frontend** | Next.js, React, TypeScript, TanStack Query, Playwright (E2E) |
| **API & Persistence** | FastAPI, Python 3.12, Pydantic, SQLAlchemy, Alembic, PostgreSQL (Neon) |
| **Ingestion & Cache** | Celery, Redis (Upstash), SeaweedFS S3 |
| **Retrieval & Vectors** | Qdrant, FastEmbed BGE, BM25, local cross-encoder |
| **LLM & Agents** | Groq (`openai/gpt-oss-120b`) or local Ollama, structured outputs, LangGraph |
| **Evaluation** | Synthetic fixtures (`evaluation/`), deterministic metrics, manual review, Langfuse |
| **Operations & Hosting** | Docker Compose, Caddy, GitHub Actions CI, Vercel, Render |
