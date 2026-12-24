# Phase 6 — Frontend foundation, authentication and workspaces

Working implementation grouping for the first three Phase 6 checkpoints. Reconcile with the existing MASTER_ROADMAP.md before sign-off. No scope or roadmap edits are made by this pack.

## Architecture

Next.js App Router route group (worksphere) wraps an AuthProvider. Public login/register pages and the protected layout share one memory-only SessionClient instance. FastAPI remains authoritative for all user and workspace authorization. The protected layout is a UI guard, not a security boundary.

## Routes

| Path | Purpose |
| --- | --- |
| /login | Existing user login |
| /register | New user registration |
| /dashboard | Authenticated overview based on API data |
| /workspaces | Paginated workspaces and creation form |
| /workspaces/[workspaceId] | Workspace details |

The existing landing page, system status page, root layout and global CSS are left intact. Workspace member management, document screens, upload, and all AI integration remain out of this pack.

## API integration

The browser uses NEXT_PUBLIC_WORKSPHERE_API_BASE (default http://localhost:8000/api/v1).
The browser sends Origin automatically; cookie-mutating auth requests include credentials and X-CSRF-Protection: 1. Access grants remain in memory, refresh tokens remain HttpOnly cookies. Ordinary authenticated requests omit cookies and send a bearer token. Only authentication failures trigger one refresh and one retry; no network or 5xx mutation replay. Never store tokens in localStorage/sessionStorage or log them.

Web Locks serialize session mutations across supported tabs; BroadcastChannel signals session changes without transmitting credentials. In unsupported browsers, only within-tab serialization is guaranteed. Use a single tab for auth testing there. Verify multi-tab behavior in a supported browser. HTTPS, secure cookies, CORS allowlists and deployment topology need production verification separately.

## Acceptance checks

- New user can register then log in.
- Guest cannot view protected pages; backend must independently authorize every API call.
- Authenticated user sees actual workspace list and details, can create a workspace.
- Reload restores a session via HttpOnly refresh cookie. Sign-out revokes/clears the session and returns to login.
- Unauthenticated, unavailable, empty and error states are distinguishable.
- No access/refresh tokens in browser storage or console.
- Unit tests, lint, type-check and production build pass.
- Actual backend/browser integration is demonstrated on the user's machine.
