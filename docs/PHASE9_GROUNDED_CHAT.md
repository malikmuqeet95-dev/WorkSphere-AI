# Phase 9 P09-S04–06: reranking and grounded chat

## Design
Existing authenticated POST /api/v1/workspaces/{wid}/conversations/{cid}/messages/stream
accepts optional mode ("general" or "knowledge"). API default general preserves existing
clients; the browser defaults to knowledge. General mode retains streaming and recent
general conversation memory; it excludes knowledge turns from general prompt history.
Knowledge mode uses standalone questions, no automatic query rewriting or prior assistant
answers as evidence. The old retrieval diagnostic API remains hybrid RRF by default.

The knowledge pipeline uses the existing hybrid search (20 authorized candidate passages)
and local FastEmbed Xenova/ms-marco-MiniLM-L-6-v2 CPU cross-encoder, at most 20 pairs,
8 per batch. The primary raw score gate >= 0 remains. If no candidate meets it, a provisional
fallback gate >= -8.79 is used, based on a six-answerable/six-unrelated synthetic
calibration fixture (lowest positive -6.398354; highest unrelated -11.190813).
This is not a probability or a production-calibrated answerability metric.
A related but unanswerable question may still pass relevance; the model must
abstain when the supplied evidence lacks its answer. Evaluate wider held-out
datasets before production use. Model download is explicit; runtime uses local
cache only. Sparse analyzer diagnosis is read-only; if a queried word is removed by the
analyzer, zero keyword results are expected, and hybrid still has its dense branch.
The real Friday audit found four valid scoped hits with negative server scores.
Sparse candidates now require overlap with their returned stored named sparse
vector rather than score positivity; raw finite scores and deterministic ranking
are preserved. Nonpositive scores are logged without document data. Negative
server IDF-like scores are abnormal for positive BM25 weights; this application
correction does not repair Qdrant statistics. Review index/version health before
production. No collection mutation, version change, or reindexing is performed.

Context uses at most five unique bounded nonblank passages (max 2000 chars each,
prompt budget 7500 chars before final grounding instructions). User question and text
are untrusted JSON data. Existing grounded prompt gets an explicit inline-label and
abstention suffix, and the existing structured output provider contract is reused.
No LLM call if no evidence survives the gate. A provider answer may also abstain.
Other provider answers must report one or more unique authorized source_labels. The real
Groq diagnostic returned a correct answer with two valid source labels but zero inline
markers; it failed only the redundant inline formatting check. If all inline markers
are absent, the server appends the explicitly declared labels in source order as
answer-level citations before persistence and SSE delivery. Existing correct inline
references are preserved; partial, mismatched, unknown, malformed or duplicate declared
references still fail closed. A missing declaration is never inferred from retrieval.
Exact abstention requires no source labels. This checks source identities, not factual
entailment or per-claim attribution for appended labels. Prompt injection resistance is
layered, not guaranteed.

Before provider use and finalization, the workspace/member/owner and document/chunk
generation, status, version, content and locator are rechecked against PostgreSQL.
No vector-store content trusted. No transaction is held during inference or network call.
Existing message_citations table stores only referenced source labels and scoped chunk IDs.
Final answer, citations and provider usage event are committed atomically.
Local abstention produces a completed message but no usage row.
Audit marker RAG_TURN_RESERVED distinguishes the mode for replay; request IDs cannot
change content or mode. Conversation history supplies currently valid source identity;
invalidated sources cannot download via the citation. Historic answer text remains in the
owner's conversation after deletion, but will not be reused as evidence. No DB migration.
Existing conversation endpoint and SSE events are preserved.

Grounded output is buffered and delivered as a committed delta, citations and done,
rather than forwarding unvalidated tokens. General output still uses incremental SSE.
No automatic retry or fallback to an ungrounded answer. Provider calls use the existing
LLM settings, including explicit cloud opt-in. Questions and chosen passages may go
to that provider; use synthetic or approved documents only. No new paid service.

## Verification
Run scripts/phase9_rerank.py diagnose, prewarm and smoke; run new rerank/context tests.
Enable WORKSPHERE_RUN_DB_TESTS=1 for test_phase9_rag_postgres.py and regression.
Run scripts/verify_phase9_final.ps1. Then use scripts/phase9_rag.py live with the
synthetic policy workspace only. It creates a new test conversation and makes real
provider call(s) under your existing configuration. User must verify local cache,
actual server, provider, browser citation locations and source download, abstention,
and isolation before sign-off. No model quality guarantees from synthetic tests.
