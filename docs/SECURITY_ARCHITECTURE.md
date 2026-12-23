# WorkSphere AI - Security Architecture

Version: 1.0
Checkpoint: P02-S05
Status: Proposed design baseline

## 1. Authentication Controls

- SEC-AUTH-001: Hash passwords using Argon2id.
- SEC-AUTH-002: Enforce password validation and safe input limits.
- SEC-AUTH-003: Issue short-lived signed JWT access tokens.
- SEC-AUTH-004: Validate JWT signature, expiry, issuer and audience.
- SEC-AUTH-005: Generate cryptographically random refresh tokens.
- SEC-AUTH-006: Store only refresh token hashes.
- SEC-AUTH-007: Rotate refresh tokens transactionally.
- SEC-AUTH-008: Revoke refresh sessions on logout or detected reuse.

Initial configuration:
- Minimum password length: 12 characters.
- Access token lifetime: 15 minutes.
- Refresh session maximum lifetime: 7 days.
- Access tokens stored in frontend application memory.
- Refresh tokens stored in HttpOnly cookies.
- Production cookies require Secure and appropriate SameSite.
- Validate Origin and apply CSRF protection to cookie endpoints.
- Do not expose refresh tokens through JSON responses.
- Track refresh token family and rotation relationships.
- Refresh reuse revokes the affected token family.
- Check account activity on protected operations.
- Logout does not automatically invalidate existing access JWTs.

## 2. Authorization Controls

- SEC-RBAC-001: Require authentication on protected endpoints.
- SEC-RBAC-002: Verify active workspace membership.
- SEC-RBAC-003: Enforce workspace-specific ADMIN and MEMBER roles.
- SEC-RBAC-004: Validate nested resource ownership.
- SEC-RBAC-005: Restrict private conversations to their owners.
- SEC-RBAC-006: Prevent removal of the last workspace administrator.
- SEC-RBAC-007: Revalidate permissions before protected agent actions.
- SEC-RBAC-008: Deny unauthorized operations by default.

### Permission matrix

| Permission | ADMIN | MEMBER |
|---|---|---|
| View workspace | Yes | Yes |
| Update workspace | Yes | No |
| Manage members | Yes | No |
| Upload documents | Yes | No |
| View and download documents | Yes | Yes |
| Delete documents | Yes | No |
| Retry ingestion | Yes | No |
| View all ingestion jobs | Yes | No |
| Create conversations | Yes | Yes |
| Access own conversations | Yes | Yes |
| Access other private conversations | No | No |
| Ask RAG questions | Yes | Yes |
| Start agent workflows | Yes | Yes |
| View own agent runs | Yes | Yes |
| Review safe workspace workflow audit metadata | Yes | No |
| Approve own authorized protected actions | Yes | Yes |
| View internal requests | Yes | Yes |
| View usage analytics | Yes | No |
| View audit logs | Yes | No |

Authenticated users may create workspaces.
Workspace creators become administrators.
Roles are never trusted solely from frontend state.

## 3. Data Isolation Controls

- SEC-DATA-001: Scope relational queries to authorized resources.
- SEC-DATA-002: Apply mandatory Qdrant workspace filters.
- SEC-DATA-003: Revalidate retrieved chunks against PostgreSQL.
- SEC-DATA-004: Namespace Redis cache keys by workspace and user.
- SEC-DATA-005: Keep object storage private.
- SEC-DATA-006: Authorize file downloads before issuing access.
- SEC-DATA-007: Invalidate derived data after document deletion.
- SEC-DATA-008: Revalidate permissions and state on background jobs.

Use composite constraints where practical to prevent
cross-workspace relationships.

Signed download URLs must have short expiration.
Never construct storage paths from untrusted filenames.
No public buckets containing private documents.

## 4. AI Security Controls

- SEC-AI-001: Treat retrieved documents as untrusted data.
- SEC-AI-002: Separate system instructions from retrieved context.
- SEC-AI-003: Validate structured model outputs.
- SEC-AI-004: Restrict agent tools using server-side allowlists.
- SEC-AI-005: Enforce human approval for protected actions.
- SEC-AI-006: Bind approval to immutable action payload.
- SEC-AI-007: Enforce model and agent execution budgets.
- SEC-AI-008: Validate citation identifiers and source access.
- SEC-AI-009: Prevent model access to secrets and unrestricted tools.
- SEC-AI-010: Test prompt injection and cross-workspace leakage.

Do not provide arbitrary shell execution, arbitrary SQL
execution or unrestricted network access to the agent.

Prompt instructions cannot grant permissions.
Tool authorization is independent of LLM output.

## 5. Operational Security Controls

- SEC-OPS-001: Enforce HTTPS in production.
- SEC-OPS-002: Configure explicit CORS origin allowlists.
- SEC-OPS-003: Validate uploads and bound parser resource usage.
- SEC-OPS-004: Apply Redis-backed rate limiting.
- SEC-OPS-005: Store secrets outside source control.
- SEC-OPS-006: Redact sensitive information from logs and traces.
- SEC-OPS-007: Return safe structured API errors.
- SEC-OPS-008: Audit security-sensitive operations.

### Initial rate limits

- Login: 5 attempts per minute per account and IP policy.
- Registration: 5 requests per hour per IP.
- Chat: 10 requests per minute per user.
- Upload: 10 requests per hour per user.
- Agent execution: 5 requests per minute per user.

These are configurable starting limits.
Use trusted proxy configuration for client IP detection.
Avoid permanent account lockout based on untrusted requests.

## 6. Security Verification Scenarios

- ST-001: Invalid and expired JWT rejection.
- ST-002: Refresh rotation and reuse detection.
- ST-003: Logout and refresh session revocation.
- ST-004: Unauthorized workspace access rejection.
- ST-005: Member attempting administrator operations.
- ST-006: Private conversation ownership enforcement.
- ST-007: Cross-workspace vector retrieval prevention.
- ST-008: Cross-workspace cache isolation.
- ST-009: Unauthorized document download rejection.
- ST-010: Prompt injection and unauthorized tool requests.
- ST-011: Duplicate approval execution prevention.
- ST-012: Malicious or oversized file upload rejection.
- ST-013: Rate limit enforcement.
- ST-014: Secret and sensitive log redaction.
- ST-015: CSRF and disallowed origin rejection.

## 7. Threat Model

Primary assets:
- User credentials and sessions.
- Private workspace documents.
- Conversation histories.
- Agent approvals and business records.
- Provider API keys.
- Usage and audit information.

Trust boundaries:
- Browser to API.
- API to databases and object storage.
- API to background workers.
- Application to external AI providers.
- LLM output to controlled tool execution.

Use synthetic or non-sensitive documents for initial
hosted-provider development and evaluation.

Review provider data handling before processing
real confidential business documents.

## 8. Limitations

These are design controls, not verified protections.
Security tests must be implemented and executed.
Advanced enterprise identity, SSO and security
infrastructure remain outside the reduced MVP.
