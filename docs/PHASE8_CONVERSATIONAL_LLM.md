# Phase 8 Steps 4–6 — Conversational LLM service

## Scope and implementation choices

Retain the selected provider and existing project configuration. No new API
key, dependency, paid fallback, migration, Docker service or volume is needed.
Cloud access stays opt-in; the configured provider receives the user's general
question and recent completed conversation pairs. Do not enter private or
confidential workspace text. No workspace files, retrieved chunks, tools or
document citations enter Phase 8 prompts.

### P08-S04 — Structured outputs

`app.llm.structured.generate_structured` uses Groq strict JSON schema
(`response_format.json_schema`) or Ollama native `format`, not JSON prompt
guessing alone. The local Pydantic validator additionally rejects extra or
duplicate fields, invalid types, blank answers, truncated results and
source labels outside the caller's allowlist. Label presence is not proof
that a claim is supported by evidence. Phase 9 supplies actual retrieval
and citation checks. Groq strict structured output and streaming are
separate modes (provider limitation). Official reference:
https://console.groq.com/docs/structured-outputs

### P08-S05 — Streaming and persistence

Authenticated POST returns SSE. We use fetch rather than EventSource because
the request is a POST and authorization is an in-memory bearer token. The
backend forwards real provider deltas, not artificial typing effects.

1. Validate active actor and workspace membership, require conversation owner.
2. Lock workspace then conversation in a short transaction. Reserve USER
   (COMPLETED) and ASSISTANT (STREAMING) rows with the existing unique
   client_request_id/role constraint. Repeated completed request with identical
   content replays the persisted answer without another provider request.
   Repeated active/failed requests or different content return 409.
3. Release transaction before network inference. Use general_chat:v1 and
   bounded history: up to five complete prior pairs, 12,000 total characters.
4. Stream start, delta, citations (empty in general mode), done, or safe error.
5. Atomically finalize the assistant and usage record before done. Never
   persist partial text as a complete answer. Disconnect cancels the upstream
   session when possible. A 10-minute stale lease allows recovery if process
   termination or DB outage prevents cleanup. A stale lease does not invent
   a usage row. Completed historical conversations remain private to owner.

Conversation create/list/detail/rename/delete, paged history, stream, and
admin-only usage summary use existing approved API paths. No new DB tables.
Delete cascades conversation messages and citations; accounting rows remain.
A live generation blocks another generation/deletion for that conversation.

### P08-S06 — Reliability and accounting

Chat limits: 2,000 characters per user question, 16,000 answer characters,
provider wire limit 1 MiB, 16,384 frames, existing provider token cap, and
10 stream requests per user per minute (Redis, fail closed). Existing
`LLM_TIMEOUT_SECONDS` is a wall-clock provider streaming budget including
retry/backoff, in addition to per-operation HTTP timeouts. Up to two configured
retries for transient network/upstream errors only before any visible output,
with 0.5s/1s exponential backoff. Never replay after a delta. No automatic
retry for auth, quota (429), invalid response, truncated output or timeout.
The earlier nonstream completion and the structured smoke use per-I/O HTTP
timeouts and one attempt, not the streaming wall-clock/automatic retry policy.

Usage rows record actual reported token counts (nullable), provider, model,
operation, latency, user/workspace and trace_id equal to assistant message UUID.
Successful finalization writes one row; failed finalization records unknown usage
unless the provider reported usage. Cost is NULL, not zero, because account
billing, prior retried requests and unreported usage cannot be established
from these data. Summary counts known tokens and unknown events separately.
This is application telemetry, not a provider invoice or quota guarantee.
An abandoned stale reservation may have no usage row; no fabricated counts.

Frontend session transport supports SSE without buffering JSON, reuses existing
bearer/refresh logic, cancels active streams on unmount/account change, parses
UTF-8 frames, rejects malformed or incomplete streams, and reloads persistent
history. General chat explicitly disclaims document access.

## Local verification

- `python scripts/phase8_chat.py structured`: one real synthetic structured call.
- `python scripts/phase8_chat.py stream`: one real synthetic streaming call.
- `python scripts/phase8_chat.py routes`: eight protected API operations,
  no provider call.
- `powershell -ExecutionPolicy Bypass -File scripts/verify_phase8.ps1`:
  infrastructure, provider configuration (no key), API paths, backend lint,
  migration drift, opt-in local PostgreSQL and Redis tests, frontend automated
  tests and build. Live smoke and browser evidence are separate.
- Manual: create chat, ask two related general questions, reload, reopen,
  rename, stop a response, and delete a disposable conversation. Inspect
  admin-only usage summary for positive counters or explicit unknown events.
  Verify non-owner account cannot access conversation even in same workspace.
  Never expose tokens, keys or confidential data in screenshots or terminal logs.
