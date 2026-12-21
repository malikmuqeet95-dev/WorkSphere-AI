# WorkSphere AI - Technology Stack

Version: 1.0
Checkpoint: P02-S06
Status: Selected technologies; compatibility validation pending

## 1. Technology Register

- TECH-001: Python 3.12
- TECH-002: Node.js supported LTS release
- TECH-003: Next.js
- TECH-004: React
- TECH-005: TypeScript
- TECH-006: Tailwind CSS
- TECH-007: shadcn/ui
- TECH-008: TanStack Query
- TECH-009: FastAPI
- TECH-010: Pydantic v2
- TECH-011: SQLAlchemy 2.x
- TECH-012: Alembic
- TECH-013: Uvicorn
- TECH-014: PostgreSQL 16
- TECH-015: Qdrant
- TECH-016: Redis
- TECH-017: Celery 5.x
- TECH-018: SeaweedFS (v4.58, pinned digest) and S3-compatible storage
- TECH-019: Groq API (Free-first LLM provider)
- TECH-020: LangChain
- TECH-021: LangGraph
- TECH-022: Sentence Transformers
- TECH-023: FastEmbed
- TECH-024: PyMuPDF
- TECH-025: python-docx
- TECH-026: tiktoken or model-specific tokenizer
- TECH-027: PyJWT
- TECH-028: argon2-cffi
- TECH-029: Langfuse
- TECH-030: Ragas and custom evaluation metrics
- TECH-031: Pytest
- TECH-032: Vitest
- TECH-033: Playwright
- TECH-034: Docker
- TECH-035: Docker Compose
- TECH-036: GitHub Actions
- TECH-037: AWS target deployment platform

## 2. Model Candidates

- MODEL-001: openai/gpt-oss-120b candidate via Groq API
- MODEL-002: BAAI/bge-small-en-v1.5 dense embeddings
- MODEL-003: Qdrant/bm25 sparse retrieval
- MODEL-004: cross-encoder/ms-marco-MiniLM-L6-v2 reranker

Dense embedding dimension: 384.

Use provider-independent model configuration.
Validate model availability and API access.
Evaluate quality, latency and cost before final tuning.
Use CPU-compatible local retrieval models initially.
No local GPU is required by the proposed baseline.

## 3. Version Management

Python target: 3.12.
PostgreSQL target: 16.
SQLAlchemy target: 2.x.
Pydantic target: 2.x.
Celery target: 5.x.

Resolve exact package versions in Phase 3.
Use a separate WorkSphere AI virtual environment.
Do not reuse another project's environment.

Validate Python package compatibility.
Validate Next.js, React and Node.js compatibility.
Validate Qdrant dense and sparse vector support.
Validate Redis and Celery broker compatibility.
Validate LangGraph persistence dependencies.
Validate Langfuse SDK and provider integration.

Record resolved Python dependency versions.
Commit the frontend package lockfile.
Pin tested container image versions.
Avoid unpinned latest tags in reproducible deployments.

## 4. Cost and Infrastructure Policy

Use local Docker Compose infrastructure initially.
Use hosted LLM calls only when needed.
Track provider token usage and estimated cost.
Configure model budgets and request limits.
Do not assume hosted services are free.
Select production infrastructure according to
measured requirements and available budget.

## 5. Deferred Technologies

Advanced microservices, Kubernetes, enterprise SSO,
complex monitoring infrastructure, advanced multi-agent
systems and other deferred features remain governed
by FUTURE_BACKLOG.md.

The existing 21-item backlog remains unchanged.

## 6. Verification Status

Technology selection is documented.
Exact version compatibility has not yet been tested.
Model availability and quality have not been verified.
Dependency installation belongs to Phase 3.


## 7. Free-First LLM Policy

Primary provider: Groq API.
Primary candidate: openai/gpt-oss-120b.

Alternative candidates:
- Google Gemini Flash or Flash-Lite free tier.
- Ollama with a hardware-compatible local model.

Use only verified free-tier API access during development.
Do not enable paid billing automatically.
Do not automatically fall back to paid providers.
Handle quota exhaustion and provider unavailability.
Use mocked LLM responses for automated tests.
Use synthetic documents for hosted API evaluation.

Model availability, account quotas, structured outputs,
streaming and tool calling must be verified in Phase 8.

Additional provider adapters are optional.
Cloud infrastructure costs are evaluated separately.

