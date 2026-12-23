# WorkSphere AI — Phase 5 Steps 4–6: HTTP security and RBAC

## Implementation scope
- P05-S04: six authentication operations, bearer identity dependency, short
  access JWTs and refresh cookies, credential-safe JSON errors and response
  cache protection, strict browser Origin and custom header CSRF prevention,
  credentialed explicit CORS and Redis auth throttling.
- P05-S05: seven workspace operations, four document metadata/intent
  operations; actor comes from server-verified JWT; active user, membership,
  workspace scope and ADMIN role checked in existing transactional services.
- P05-S06: tests for HTTP request/response security, actual mounted API with a
  disposable PostgreSQL database, and Redis atomic counter expiry.

## Security boundary
- Refresh cookie: worksphere_refresh, Path=/api/v1/auth, host-only,
  HttpOnly, SameSite=Lax, Secure by default. Local development may explicitly
  disable Secure only with loopback frontend origins. Production needs HTTPS
  and same-site frontend/API hosts; cross-site deployment is not supported
  by this cookie configuration. Do not keep local insecure settings in deployment.
- Register, login, refresh and logout require exact Origin allowlist membership
  plus X-CSRF-Protection: 1. The header is a preflight guard, NOT a secret
  token. Non-browser clients must deliberately send the same headers.
  Explicit CORS policy and exact Origin validation are both required.
- Bearer access JWTs go only in Authorization, not cookies. Never trust a
  client user_id, workspace role, or raw forwarded IP header.
- For rate limiting, register 5/hour/IP; login 5/minute/IP and normalized
  account; refresh/logout 30/minute/IP. Counts are fixed-window and TTL-bound.
  Redis outage fails closed (503) for auth mutation endpoints. Proxy trust
  and distributed abuse protection are deployment work. HMAC key identifiers
  avoid putting email or IP plaintext into counters.
- All small JSON routes enforce 16 KiB max streamed body. Upload/SSE require
  different route boundaries later. No raw inputs in validation errors.
- Explicit 401, 403, 404, 409, 413, 422, 429 and 503 responses. 404 hides
  inaccessible workspace/resource existence. Session revocation does not
  invalidate access JWTs already issued; they expire within 15 minutes.
- Concurrent refresh requires frontend single-flight coordination in Phase 6.
- No file content routes, no background worker, no new migration. Document
  delete and retry accept durable database intent only; actual cleanup and
  processing are Phase 7. No claim that 40 API contracts are implemented.
- Final sign-off pending local tests with both opt-ins enabled. Production
  hardening and all future AI permissions remain separate milestones.

References: FastAPI CORS/custom APIRoute docs, OWASP CSRF Prevention Cheat
Sheet, Redis rate limiter docs, existing SECURITY_ARCHITECTURE.md.
