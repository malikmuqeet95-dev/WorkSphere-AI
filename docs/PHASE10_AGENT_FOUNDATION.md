# Phase 10 — Agentic AI and Workflow Automation (Steps 1–3)

## Scope

- P10-S01: Internal versioned state, transition validation, strictly typed
  workflow request and tool contracts, immutable registry, bounded dispatcher.
- P10-S02: TOOL-001 search_knowledge and TOOL-002 summarize_document.
- P10-S03: TOOL-003 generate_report, a structured cited draft (not execution).

No new dependencies or migrations. No new HTTP routes, model-selected tool loop,
UI, persistent agent run, approval record, internal request, or workflow audit
history yet. Existing chat and document endpoints are unchanged. The
idempotency key is a contract only until persisted orchestration is implemented.
These tools return inference metadata; persistent agent usage is a later
integration task, not an accounting claim for this batch. Smoke login/logout
can update the normal authentication session.

## Trust boundary

Trusted application code constructs ToolScope from authenticated actor,
workspace, and explicit cloud consent, never from model-supplied arguments.
Each tool authorizes through the existing active membership service. Retrieval
uses the Phase 9 search service. Summaries take at most five current READY
chunks from one authorized document in chunk order; context budget, duplicate
elimination and truncation can reduce coverage. complete_document refers to
source coverage, not exhaustive claims or a guarantee of answer accuracy.

Evidence is checked against PostgreSQL before provider requests and before
returning results. Rechecking is a point-in-time authorization check, not a
lock held across model inference. Retrieval/reranking happens locally. Groq
inference requires both existing environment-level opt-in and scope consent.
No provider call needed when no evidence exists. Evidence is untrusted data
and cannot grant permissions or invoke other tools.

Reports reuse Phase 9 retrieval/reranking and the existing adapter's strict
JSON schema mode. Validate every section's source labels, bind them to source
snapshots, normalize omitted display markers, reject malformed/conflicting
labels and partial provider output. An abstention contains no sources or
findings. Recommendations are drafts, never actions. Citation validation
checks source identity and presentation, not proof of semantic entailment.

## Limits and next steps

8 calls, 15 graph steps and a 120-second active budget. The dispatcher counts
attempts (including rejected arguments), serializes calls, checks the deadline
before/after operations and bounds the configured network timeout by remaining
time. It cannot forcibly interrupt synchronous database/model calls: this is a
soft elapsed-time boundary, not a hard execution deadline. The declared 24-hour
approval expiry and approval transitions are contracts only; no approval
execution is implemented.

P10-S04–06 will add internal request preparation and a protected execution
service, persisted idempotency, LangGraph, durable human approval, audit
history, API/UI integration and execution tests.

## Report reliability correction (business_report:v2)

The original Phase 10 live smoke returned LLM_BAD_RESPONSE only on TOOL-003.
The sanitized error does not identify the exact rejected field. Version 2
requests a concise report with no model-generated inline markers, one finding
for a single documented fact, and an empty recommendations list unless a
recommendation is explicitly supported. The provider schema restricts
source-label items to the exact scoped evidence labels. Local validation is
unchanged in strictness: unknown, duplicate, missing or contradictory citations
are rejected; a completed report requires a cited summary and cited findings.
The validated source labels are rendered as inline citations by the server.

The report error now carries a safe fixed diagnostic stage. No raw model
response, prompt, credential, token, or document text is included in an error.
The existing LLM_BAD_RESPONSE code remains unchanged. No automatic retry or
fallback is introduced. The output token cap and provider timeout are unchanged.

Run `python scripts/phase10_tools.py report-probe` for an explicitly approved,
single-call synthetic report probe without workspace access or database writes.
Run the existing workspace live smoke for full acceptance. Offline tests use
real HTTP adapters with mocked responses; only live inference can verify the
configured provider in the user's environment.
