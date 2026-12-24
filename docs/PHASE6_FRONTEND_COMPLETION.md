# Phase 6 — Remaining frontend implementation

## Roadmap reconciliation

- P06-S01: Existing responsive navigation/layout retained.
- P06-S02: Existing verified auth and protected UI retained.
- P06-S03: Added TanStack Query 5, typed query keys, cancellable workspace queries and creation mutation.
- P06-S04: Workspace dashboard integration, document list/detail and admin-only delete/retry intent interface.
- P06-S05: Workspace-scoped chat layout, draft question editor, paginated conversation/message history components and provisional read adapters. **Actual history and AI generation remain pending Phase 9.**
- P06-S06: Query loading/error/empty states, protected route loading and error boundary, existing responsive styles plus new responsive knowledge layouts, 19 new Node tests.

## Integration boundaries

The Phase 5 backend currently exposes document GET list, GET detail, DELETE intent and POST retry intent. Requests remain bearer-authenticated and server-authorized. The admin capability is derived from a successful administrator-only members endpoint probe (response data discarded); failure or lack of permission disables intent actions. A 202 response is an intent acceptance, not completed processing or deletion. Upload/download/physical cleanup arrive in Phase 7. Fresh workspaces may have zero documents; no sample records are seeded.

The chat page is protected and workspace-scoped. Live conversation API is NOT present yet. The draft is memory-only, cannot be sent, and is not persisted. History is disabled by default. The read adapter follows preliminary API contracts (GET conversations and GET messages), with provisional scoped DTO validation. The default build makes no requests to unimplemented chat endpoints. Do not enable NEXT_PUBLIC_WORKSPHERE_CHAT_HISTORY_ENABLED until Phase 9 verifies the deployed response schema, ownership and pagination. Streaming, persisted conversation writes, citations tied to real retrieved records and send remain Phase 9 work.

## Query cache and safety

One in-memory QueryClient per authenticated UI scope, keyed by user identity. Client subscription clears cache on invalidation or user switch. No local/session storage or query persistence. Workspace/document/chat query keys include account and applicable workspace/pagination IDs. AbortSignal is passed to the existing SessionClient. TanStack automatic retries are disabled because the session client alone refreshes once for 401. Mutations use no automatic retries and networkMode always to avoid delayed offline replay.

Use localhost consistently. Keep backend authorization, CSRF, refresh cookie and rate limits unchanged. No migration changes or backend dependencies. The API client from the first Phase 6 session is retained with one additional identity guard: a refresh grant for another user invalidates the current session rather than replaying the previous request under a different account.

## Acceptance

- Existing registration/login/dashboard/list/create/detail/reload/logout regression works.
- TanStack Query dependency is installed/locked; query and mutation tests pass.
- Document page renders actual API list or empty/error state; details and admin intents work when records exist. No unsafe database seeding; if empty, verify actual mutations after Phase 7.
- Chat displays explicit not-connected state, draft entry works, Send disabled; no requests to unavailable chat APIs by default.
- Check mobile layouts, cross-workspace access, anonymous navigation and outage recovery. No credentials in screenshots/logs.
- Run ESLint, all 37 Node tests, TypeScript, production build and git diff check; record implementation boundaries in PROJECT_PROGRESS.md rather than claiming real chat or ingestion completed.
