# Phase 12 — release candidate

## Step 1: authentication and workspace isolation

Review findings and controls:
- Server-side bearer validation and active account checks apply to all 32 workspace/profile operations in the reconstructed OpenAPI. Scope and roles remain enforced in PostgreSQL services; bearer declarations alone do not establish isolation.
- Retain existing composite foreign keys, current-generation validation, owner-only chat/run histories, approval binding, one-time approval consumption, and workspace membership rules.
- Downloads now revalidate membership and document identity after remote object reads. No network I/O while holding the workspace transaction lock.
- Browser auth still requires exact origins and explicit CSRF header for cookie routes. Non-loopback origins require HTTPS/secure cookies. Phase 13 must configure HTTPS, proxy trust, and deployed origins.
- Run previous PostgreSQL/auth/approval/retrieval tests and real two-account browser/API scenario. No claim of penetration-tested security.

## Step 2: resource limits and injection

Shared Redis rate caps are per authenticated identity, independent of workspace ID, and aggregate AI search/chat/agent creation. Existing endpoint-specific limits also apply. Counters are atomic with expiry; auth/rate failures fail closed. The prompt marks document/question content as data, never authority; unauthorized tools, fake labels, and invalid output remain blocked. Prompt injection is not solved by wording alone; enforce authorization, structured output, limited tool registry and human approval outside the model.

## Step 3: optimization

Candidate-only Redis cache is opt-in via process environment WORKSPHERE_SEARCH_CACHE_ENABLED=1. HMAC keys include actor, workspace, query, retrieval mode/limit, embedding version and all READY document IDs/generations. Signed values contain only candidate identifiers and numeric scores, TTL 45 seconds; cache miss/corruption/outage bypasses cache. Database authorization and current chunks are checked on every hit, not replaced by Redis. No cached prompt, answer, raw query, or source text. No global cache flush. Disabling the feature requires restarting API with the environment flag absent/0. Benchmark cold versus warm; no required speedup for one sample.

## Step 4: failure handling

Bound malformed/duplicate Content-Length and JSON/upload read time; sanitized errors with request correlation IDs. Protected responses include no-store, nosniff, DENY, no-referrer. Route-template access logging does not log bodies, tokens, exception text or user-controlled path. Review existing Uvicorn/proxy access logging separately before production. Rate store outage yields 503 for rate-limited routes (cache-only failure is independently bypassed). Do not weaken limits to make tests pass. This is local MVP hardening, not production DDoS protection.

## Step 5: browser E2E

Use explicit Playwright opt-in against loopback only, Chromium, one worker, no retry/trace/video/screenshot recording (avoid credential leakage). Two synthetic accounts and two synthetic workspaces remain; one approved synthetic request and one rejected draft. No cloud inference. Run in development/test database, not production. The registration limit allows only five per IP per hour; if exceeded wait normally rather than disabling it. Existing frontend lint, unit tests, production build and TypeScript are consolidated with backend tests and coverage. Install Playwright before running build because the config/test files are TypeScript.

## Step 6: quality release gate

Phase 11 uploaded review was not a quality pass: Q09, Q20 and Q21 incorrectly abstained; 15/18 held-out questions earned relevance/groundedness/citation marks. Preserve original results. The new rank-diverse-v2 context policy admits a bounded set of distinct, already-authorized top hybrid candidates alongside high cross-encoder scores. This addresses plausible evidence omission without hardcoding fixture answers or lowering score thresholds. It may cause extra inference on unrelated queries; strict abstention and citation validation still apply. Scope validation remains mandatory. The original held-out set is now a regression set, so eight extra questions are separately supplied; these are new wording/fact combinations on the *same* synthetic corpus, not independent enterprise data.

Re-run the entire original 26-case evaluation with cache disabled, unchanged references, original acceptance gates and the same model/pricing configuration. Grade all rows anew (never copy prior grades by default); require quality_pass true, no execution errors and the original gates. Run eight release probes and review their citations and factual claims manually. Exact reference matching is a proxy, not semantic entailment. Require all eight release probe proxies and manual decisions to pass. A failed check blocks release, not a reason to reduce a metric.

No schema migration, real .env, real account credentials, cloud provider change or production deployment in this package. Synthetic results only; release reports should stay outside the repo. Remaining production items include deployment TLS, secret rotation, dependency/vulnerability scanning and resource/load testing. See Phase 13 roadmap.

After manually scoring every release review row with 0 or 1, run:
```powershell
python scripts/phase12_verify.py review-release --regression-run $regressionRun --probe-run $probeRun
```
This recomputes the original Phase 11 gate, checks that both runs use the new context policy and the same provider/model, verifies probe identities and CSV answer/evidence integrity, and writes release_review_summary.json. It does not replace the independent browser, infrastructure, Langfuse and security gates.
