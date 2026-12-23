# WorkSphere AI — Authentication foundation (Phase 5, first three steps)

## Implementation scope

- Step 1: validated account commands, public profile, Argon2id password
  storage and verification.
- Step 2: separate auth configuration, 15-minute signed access JWT,
  registration, credential authentication and profile services.
- Step 3: random opaque refresh tokens, hash-only database storage,
  transactional login, rotation, logout and family revocation.
- These are internal services. No new HTTP routes are exposed in this pack.
  Step 4–6 will connect auth routes and cookie/CSRF/error handling,
  authenticated dependency and active-account checks, workspace/document
  permissions, rate limits and integrated tests.
- These implementation labels describe this session. Reconcile with
  exact P05 checkpoint titles in the project's MASTER_ROADMAP.md.
- No new models, tables or schema migrations, and no LLM or paid service.

## Design

- Account emails normalized to lowercase; case-insensitive identity matches
  the existing database invariant. Password contents preserved exactly.
- Minimum 12 characters on registration, maximum 128 characters and 512
  UTF-8 bytes. Passwords use Argon2id with random per-password salts,
  64 MiB memory, three passes and two lanes; benchmark locally.
- JWT HS256 only, issuer worksphere-ai, audience worksphere-api,
  mandatory iat/nbf/exp/sub/jti/token_use, fixed 900-second lifetime,
  no workspace roles in token. Local key generated from secure randomness.
- Refresh tokens: 48 random bytes represented as 64 URL-safe characters.
  Hash only stored in PostgreSQL. Family expiry fixed at initial login + 7 days.
- A user-row lock serializes session mutations; on refresh read committed
  isolation is expected. A replay of a rotated token revokes its family
  and commits before returning rejection. Separate login families survive.
- Logout revokes the refresh family, not already-issued access JWTs.
  Inactive users cannot log in, refresh, or load profiles.
- Audit events omit password, raw tokens and token hashes.
- Service methods own transaction boundaries; caller provides fresh Session.
  SessionGrant is an internal implementation detail, NOT an HTTP schema.
- Do not expose these functions directly as unauthenticated endpoints.
  Required follow-up: Redis rate limiting, exact Origin/CSRF protection,
  HttpOnly refresh cookie, Secure under HTTPS, SameSite, no-cache token
  responses, safe validation error redaction, protected route tests,
  frontend memory-only access token and single-flight refresh.
- No changes to approved 40 API contracts, 120 requirements, 21 future
  backlog items or 84 checkpoints.

References: OWASP Password Storage Cheat Sheet; RFC 9700 §4.14;
PyJWT API reference; local SECURITY_ARCHITECTURE.md and API_CONTRACTS.md.
