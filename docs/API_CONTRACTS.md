# WorkSphere AI - API Contracts

Version: 1.0
Checkpoint: P02-S03
Status: Proposed design baseline
Base path: /api/v1
Total endpoints: 40

## 1. API conventions

- JSON request and response bodies except multipart uploads and SSE.
- Bearer access token authentication.
- Refresh session through an HttpOnly cookie with appropriate production Secure, SameSite and CSRF controls.
- UUID resource identifiers and UTC ISO 8601 timestamps.
- Pagination: limit default 20, maximum 100; offset default 0.
- Member means active workspace membership, including administrators.
- Owner means active membership plus resource ownership.
- Admin means active ADMIN membership in the specified workspace.
- Validate all nested resource identifiers against the parent workspace.
- Use 404 for inaccessible resource identifiers when necessary to avoid information disclosure.
- Pydantic schemas and generated OpenAPI documentation will define implementation contracts.

## 2. Endpoint registry

### Authentication

- **API-AUTH-001** | POST | /auth/register | Public | Register user
- **API-AUTH-002** | POST | /auth/login | Public | Authenticate user
- **API-AUTH-003** | POST | /auth/refresh | Refresh session | Rotate session tokens
- **API-AUTH-004** | POST | /auth/logout | Refresh session | Revoke session
- **API-AUTH-005** | GET | /auth/me | Authenticated | Current user profile
- **API-AUTH-006** | PATCH | /auth/me | Authenticated | Update own full name

### Workspaces

- **API-WS-001** | POST | /workspaces | Authenticated | Create workspace
- **API-WS-002** | GET | /workspaces | Authenticated | List accessible workspaces
- **API-WS-003** | GET | /workspaces/{wid} | Member | Workspace details
- **API-WS-004** | PATCH | /workspaces/{wid} | Admin | Update workspace
- **API-WS-005** | GET | /workspaces/{wid}/members | Admin | List members
- **API-WS-006** | POST | /workspaces/{wid}/members | Admin | Add existing user
- **API-WS-007** | DELETE | /workspaces/{wid}/members/{uid} | Admin | Remove member

### Documents

- **API-DOC-001** | POST | /workspaces/{wid}/documents | Admin | Upload document
- **API-DOC-002** | GET | /workspaces/{wid}/documents | Member | List documents
- **API-DOC-003** | GET | /workspaces/{wid}/documents/{did} | Member | Document metadata
- **API-DOC-004** | GET | /workspaces/{wid}/documents/{did}/download | Member | Authorized file access
- **API-DOC-005** | DELETE | /workspaces/{wid}/documents/{did} | Admin | Delete document asynchronously
- **API-DOC-006** | POST | /workspaces/{wid}/documents/{did}/retry | Admin | Retry failed ingestion

### Background Jobs

- **API-JOB-001** | GET | /workspaces/{wid}/jobs | Admin | List ingestion jobs
- **API-JOB-002** | GET | /workspaces/{wid}/jobs/{jid} | Member | Get processing status

### Knowledge Search

- **API-RAG-001** | POST | /workspaces/{wid}/search | Member | Search ranked authorized passages

### Conversations & Chat

- **API-CHAT-001** | POST | /workspaces/{wid}/conversations | Member | Create conversation
- **API-CHAT-002** | GET | /workspaces/{wid}/conversations | Member | List own conversations
- **API-CHAT-003** | GET | /workspaces/{wid}/conversations/{cid} | Owner | Conversation details
- **API-CHAT-004** | PATCH | /workspaces/{wid}/conversations/{cid} | Owner | Rename conversation
- **API-CHAT-005** | DELETE | /workspaces/{wid}/conversations/{cid} | Owner | Delete conversation
- **API-CHAT-006** | GET | /workspaces/{wid}/conversations/{cid}/messages | Owner | Retrieve message history
- **API-CHAT-007** | POST | /workspaces/{wid}/conversations/{cid}/messages/stream | Owner | Generate streaming RAG answer

### Agent Workflows

- **API-AGT-001** | POST | /workspaces/{wid}/agent-runs | Member | Start agent workflow
- **API-AGT-002** | GET | /workspaces/{wid}/agent-runs | Member | List own runs
- **API-AGT-003** | GET | /workspaces/{wid}/agent-runs/{rid} | Owner | Get execution status
- **API-AGT-004** | POST | /workspaces/{wid}/agent-runs/{rid}/approvals/{aid}/decision | Owner | Approve or reject own authorized protected action

### Internal Requests

- **API-REQ-001** | GET | /workspaces/{wid}/requests | Member | List authorized business requests
- **API-REQ-002** | GET | /workspaces/{wid}/requests/{qid} | Member | View request details

### Usage & Audit

- **API-OBS-001** | GET | /workspaces/{wid}/usage/summary | Admin | AI usage and estimated costs
- **API-OBS-002** | GET | /workspaces/{wid}/audit-logs | Admin | Audit history

### System Operations

- **API-SYS-001** | GET | /health | Public | Liveness check
- **API-SYS-002** | GET | /ready | Public | Readiness check
- **API-SYS-003** | GET | /version | Public | Application version

## 3. Request and response contracts

Authentication:
- Register: email, password, full_name. Return 201 with public user profile.
- Login: email and password. Return access_token, token_type and expires_in; set refresh cookie.
- Refresh: rotate refresh session and return a new access token.
- Logout: revoke session, clear cookie, return 204.
- Me: return authenticated public user profile.
- Update me: accept full_name only; validate and return public profile. Email/password change is not part of this contract.

Workspaces:
- Create: name and optional description. Return 201 with workspace metadata; creator becomes ADMIN in the same transaction.
- Update: name and description fields. Return updated workspace.
- Add member: existing user email and role. Return membership record.
- Remove member: return 204; prevent removal of the last administrator.
- List operations return paginated authorized records.

Documents:
- Upload: multipart field file. Initial limit 20 MB. Supported PDF, DOCX, TXT and CSV. Return 202 with document_id, job_id, filename and status.
- List and details: return document metadata and processing status.
- Download: return authorized file stream or short-lived signed URL.
- Delete: return 202 with document_id and DELETING status.
- Retry: return 202 with document_id and job_id; reject conflicting active jobs.

Jobs:
- Return id, document_id, status, attempt_count, timestamps and safe error information.

Knowledge search:
- Request: query (nonblank, bounded), limit (default 5, maximum 20).
- Response: authorized ranked passages with document_id, chunk_id, source_locator, and text; no generated answer.
- Enforce active membership, READY document state, generation matching and bounded retrieval.

Conversations:
- Create: optional title. Return 201 with conversation metadata.
- Update: title. Return updated conversation.
- Delete: return 204 after authorized relational cleanup.
- Message history: paginated messages with citation metadata.
- Stream request: content and UUID client_request_id. Persist one USER and one ASSISTANT record per request. Reject reuse with different content; retry behavior must not duplicate messages.
- Stream response: text/event-stream.
- SSE events: start, delta, citations, done, error.
- start includes message_id; delta includes text; citations includes source records; done includes final status; error includes safe error code and message.
- Persist final assistant message and citations before sending done.
- Handle disconnects and incomplete messages explicitly.

Agent workflows:
- Start: workflow_type, input object and idempotency_key.
- Initial workflow_type: knowledge_assistant.
- Return 202 with run_id and status.
- Status: return run metadata, safe output and pending approval information.
- Approval decision: APPROVE or REJECT.
- Approval response: 202 with approval_id, status and run_status.
- Protected action payload comes from stored approval, never from the decision request.
- Duplicate requests must not create duplicate protected actions.
- Active run owners may decide only currently authorized actions. Admin audit does not grant access to private run payloads.
- Expired pending approvals terminate as REJECTED with reason EXPIRED; expired decisions do not execute actions. Conflicting decisions return 409.

Internal requests:
- Return id, title, description, status and created_at for authorized workspace records.
- Creation is performed only through the approved agent execution service.

Usage and audit:
- Usage summary supports bounded date range filters and returns request count, token totals, latency and estimated cost in USD.
- Audit logs support pagination and bounded action/date filters.
- Never return secrets or raw sensitive trace content.

System:
- Health: 200 when process is alive.
- Ready: 200 when mandatory dependencies are ready; otherwise 503.
- Version: application version and optional build identifier.
- Public health responses must not expose infrastructure secrets.

## 4. Standard response examples

Registration response (201):
```json
{"id":"user-uuid","email":"demo@example.com","full_name":"Demo User","is_active":true}
```

Upload response (202):
```json
{"document_id":"document-uuid","job_id":"job-uuid","filename":"policy.pdf","status":"PENDING"}
```

Paginated response (200):
```json
{"items":[],"total":0,"limit":20,"offset":0}
```

Error response:
```json
{"error":{"code":"WORKSPACE_ACCESS_DENIED","message":"You do not have access to this resource.","request_id":"request-uuid","details":[]}}
```

## 5. HTTP status policy

200 success; 201 created; 202 asynchronous acceptance; 204 no content; 400 invalid business request; 401 unauthenticated; 403 forbidden; 404 not found; 409 conflict; 413 oversized upload; 415 unsupported media; 422 validation error; 429 rate limit; 500 internal error; 503 unavailable dependency.

## 6. Security and reliability

- Server-side authorization on every protected route.
- Validate workspace membership and nested resource ownership.
- Use bounded request sizes, timeouts and rate limits.
- Never expose password hashes, refresh tokens in JSON, API keys or stack traces.
- Persist idempotency and approval state in PostgreSQL.
- Return structured errors for validation and service failures.
- After SSE headers are sent, communicate failures using an error event.
- Use fetch-based SSE consumption for authenticated POST streams.

## 7. Design limitations

This document is a preliminary API design, not an implemented OpenAPI specification.
Exact Pydantic fields, response schemas, idempotency persistence, transaction handling and authorization rules must be finalized and tested during implementation.
Review all 80 functional requirements against this endpoint registry before Phase 2 closure. Internal service requirements do not necessarily require public endpoints.
No endpoint implementation or test result is claimed.

