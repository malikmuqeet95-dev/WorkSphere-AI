# WorkSphere AI

A full-stack AI workspace for searching organizational knowledge, asking source-grounded questions and executing controlled internal workflows.

Built by Malik Muqeet as a Full-Stack AI Engineering portfolio project.

## v1.3.0 release candidate

Open **Automation studio** inside a workspace to build and validate a workflow, save a version, request publication, and run it. Existing Workflows and Approvals remain available. Each protected studio action has its own approval in **Runs & approvals**.

- Five bounded LangGraph roles share cited evidence. Local Ollama analysis is optional.
- Seven templates cover onboarding, policy research, support requests, summaries, business reports, comparisons and weekly reporting.
- Workspace administrators can authorize read-only MCP tools and optional Slack, Resend, Google Calendar and GitHub integrations.
- Upgrade through Alembic `0004_automation` before enabling the studio. Rebuild workers with LangGraph and run a single beat scheduler. Never publish a credential or put one in a workflow.

## v1.2.0 release candidate

- Extract scanned PDF pages, PNG and JPEG images locally, and inspect visible XLSX rows.
- Select up to five current documents for knowledge chat. Use Search & compare to filter results and compare two ready files or versions with exportable evidence.
- Admins can publish a selected Google Drive file or Notion page and enable hourly checks. Credentials require a dedicated server encryption key.
- Back up existing data before upgrading to Alembic `0003_connectors`. Update both the API and worker dependencies. The original chunker and hybrid search remain the defaults.

## v1.1.0 release candidate

Back up existing installations and upgrade Alembic to `0002_product` before starting the new API and workers. Review migrated editor permissions with each workspace administrator. Invitations use a one-time code shared through a trusted channel.

- Find recent work, switch teams and review pending approvals from the dashboard.
- Compare file versions, inspect chunks and open sources alongside chat.
- Download saved conversations, answers, reports and summaries as Markdown or PDF.
- Review feedback, usage, latency and historical evaluation results in separate views.

## What it does

- Workspace membership and role-based access, with authenticated document management.
- Asynchronous PDF, DOCX, TXT and CSV ingestion with durable processing status.
- Dense semantic and BM25 sparse retrieval, reciprocal-rank fusion and cross-encoder reranking.
- Streaming grounded chat with clickable source citations and an explicit insufficient-evidence response.
- Document summaries, structured business reports and AI-selected read-only tools.
- LangGraph workflow orchestration; internal requests require an explicit human decision before creation. Execution and audit history persist.
- Reproducible evaluation, token and estimated-cost accounting, metadata-only Langfuse evaluation tracing.
- Containerized single-node deployment, CI and backup/restore procedures.

## Architecture

```mermaid
flowchart LR
  U[Browser] --> G[Caddy gateway]
  G --> F[Next.js frontend]
  G --> A[FastAPI API]
  F -->|Same-origin HTTPS API| G
  A --> P[(PostgreSQL)]
  A --> R[(Redis)]
  A --> S[(SeaweedFS S3)]
  A --> Q[(Qdrant)]
  R --> W[Celery ingestion worker]
  W --> S
  W --> P
  W --> Q
  A --> E[Local embeddings and reranker]
  E --> Q
  A --> L[Opt-in LLM provider]
  A --> H[LangGraph and approval boundary]
  H --> P
  V[Evaluation runner] --> A
  V --> T[Optional Langfuse metadata traces]
```

| Layer | Technology |
|---|---|
| Frontend | Next.js, React, TypeScript, TanStack Query |
| API and persistence | FastAPI, Pydantic, SQLAlchemy, Alembic, PostgreSQL |
| Ingestion and cache | Celery, Redis, SeaweedFS S3 |
| Retrieval | Qdrant, FastEmbed BGE and BM25, local cross-encoder |
| LLM and agents | Groq or local Ollama adapter, structured responses, LangGraph |
| Evaluation | Synthetic fixtures, deterministic metrics, manual review, Langfuse |
| Operations | Docker Compose, Caddy, GitHub Actions |

## Run locally

See the [deployment guide](docs/PHASE13_DEPLOYMENT.md) and [document processing guide](docs/PHASE7_PARSE_STAGE.md). Use isolated synthetic data and private environment files. Cloud LLM calls are opt-in.

- [System architecture](docs/SYSTEM_ARCHITECTURE.md)
- [API contracts](docs/API_CONTRACTS.md)
- [Evaluation](docs/PHASE11_AI_EVALUATION_LLMOPS.md)
- [Release QA](docs/PHASE12_RELEASE_QA.md)
- [Release notes](CHANGELOG.md)

## Security and limitations

Access checks are enforced on the server, not just in the UI. Protected actions require approval, and source access is rechecked. A single-node MVP is not a highly available enterprise deployment. Synthetic benchmark scores do not establish general production accuracy. Public registration requires abuse monitoring. Cloud calls can incur charges and may transmit selected approved evidence; never upload confidential documents without authorization.

See the security design and [deployment guide](docs/PHASE13_DEPLOYMENT.md) for operating boundaries. No guarantee of perfect grounding or zero vulnerabilities is implied.
