# Phase 10 steps 4–6: bounded workflows and human approval

## Design
- Reuse the existing Phase 4 PostgreSQL tables agent_runs, agent_approvals, internal_requests, audit_logs and llm_usage_events. No migration or data reset.
- One bounded LangGraph StateGraph selects one of three read tools (explicit operation or strict provider-selected read-only plan) or performs local protected draft preparation. Model-selected plans supply only a tool enum; the server derives arguments from validated user input; no raw code, shell, URL, external system, or protected create tool is available to the model.
- The graph ends at a safe pause for a protected draft. PostgreSQL stores the validated exact action, scope, SHA-256, expiry (24 hours), state and audit. On a human's explicit matching decision, a second bounded graph resumes the state transition and the trusted SQL service creates or rejects the exact action in one transaction. No in-memory checkpoint or browser tab is needed. This uses application-level durable pause/resume, not LangGraph's native interrupt/checkpointer.
- Only the active run owner who is still a workspace member may decide. The API requires the reviewed action SHA-256 along with APPROVE or REJECT (no client-supplied title, description or actor). Expiry is checked server-side. Repeat decisions are idempotent; conflicting decisions fail. Unique approval FK and workspace lock prevent double requests. A transaction rollback leaves the approval pending and no request.
- Existing read-only tools are reused unchanged. All read evidence is rechecked on final save and source versions are checked when reading history; stale outputs are suppressed. Internal requests are visible to current workspace members and private run detail/history is owner-only. Audit timeline contains only action names and server timestamps.
- Local read search and internal requests never call a provider. Auto routing, generation and summarization use existing provider consent checks; cloud opt-in defaults false. LangSmith tracing is explicitly disabled for both graphs. Provider usage metadata from successful graph results is persisted in the existing usage table (no estimated cost fabrication); failed graph stages whose usage is not returned cannot be fully accounted for.
- MVP execution runs in the initiating HTTP request (bounded application/graph budgets; no Celery job for workflows). Duplicate start returns existing status; no automated replay after timeout or interruption. A stale RUNNING lease is failed on authorized inspection/replay; expired approval is rejected on inspection/decision. A persistent background sweeper and automatic resumable multi-step read plans are deferred.
- Each run permits at most eight tool calls and 15 graph steps; protected actions need an explicit user-selected draft and are never inferred from model text.

## Six API routes, all bearer-protected
POST/GET /api/v1/workspaces/{wid}/agent-runs
GET /api/v1/workspaces/{wid}/agent-runs/{rid}
POST /api/v1/workspaces/{wid}/agent-runs/{rid}/approvals/{aid}/decision
GET /api/v1/workspaces/{wid}/requests
GET /api/v1/workspaces/{wid}/requests/{qid}

The existing usage summary aggregates the persisted agent usage events.

## Verification
Install requirements-phase10.in in the current venv. Do not reset containers or databases. Run all new tests with WORKSPHERE_RUN_DB_TESTS=1, then the consolidated existing verification, then the separate live script in a synthetic workspace. Confirm exact action before approval. The live script persists synthetic records. The Agent workflows link on workspace overview opens the authenticated browser workflow panel. Test explicit search, summary, report, automatic read selection, draft/approve, duplicate rejection checks, access isolation, refresh and history. Existing chat and document routes must remain functional.
