# Phase 11 — AI Evaluation & LLMOps

This evaluation-only implementation is additive. It does not alter the working chat, agent, database schema, prompts, thresholds, approval execution or ingestion pipeline. Existing application usage events are read only for the dedicated workspace. Live evaluation provider usage is recorded separately; it does not create chat/agent history or internal requests. Langfuse tracing covers the evaluation runner's actual search/reranking and structured-generation/planner calls, not all interactive application traffic. Production-wide tracing and distributed performance monitoring are later work.

## Step 1: Reproducible data

The fixture has nine one-chunk synthetic text documents and 26 questions (21 answerable, five unanswerable); eight calibration, 18 held-out. Each case specifies a reference, relevant filenames, factual aliases and forbidden output where applicable. Gold questions include lexical, semantic, numerical, multi-fact, multi-document, related/unrelated unanswerable and injection cases. The script verifies canonical LF byte content and exact SHA-256. A dedicated workspace is created through authenticated endpoints and ingestion is performed by the existing worker. Before every real retrieval and before/after inference, the runner checks administrator authorization, the workspace name, all exact file IDs/digests, READY state, current embedding generations, one chunk per file, normalized text and source freshness. Do not upload real data to the evaluation workspace.

## Step 2: Retrieval metrics

Four modes: dense cosine, BM25 sparse, RRF hybrid and hybrid + local cross-encoder reranking. All use 20 retrieved candidates (the nine fixture documents fit). Document-level ranking collapses duplicate documents; Recall@K is distinct gold documents found in first K divided by gold count; MRR@K is the mean reciprocal rank of the first gold hit, or zero if it is outside K. K = 1, 3, 5. Unanswerable queries are excluded from these denominators; their grounding behavior is evaluated in Step 3. Report each split separately; never tune on held-out results. No threshold or embedding-center changes performed.

## Step 3: Grounding and citations

Uses the same local retrieval, cross-encoder, context construction, strict structured provider validation, source binding and freshness checks as Phase 9. Runs one question at a time using the configured Groq or Ollama provider only after explicit approval. Automated metrics: reference factual-slot coverage, evidence support proxy, gold-document citation precision/recall, exact insufficient-evidence response and forbidden phrase check. These are bounded fixture heuristics, not LLM-as-judge or semantic entailment. A contradictory answer can contain a gold alias. Human review is mandatory to catch extra unsupported claims, negations, irrelevant evidence and inaccurate conclusions. The runner emits an editable CSV with source text for every validated answer. Do not edit original question/answer/evidence columns. Grade each row:

- relevance: 1 if directly and fully answers the question with correct reference facts, or correctly abstains; 0 otherwise.
- groundedness: 1 if every factual claim is supported by displayed source text, or if appropriate abstention; 0 otherwise.
- citations: 1 if every factual claim is appropriately bound to the cited source(s), with no irrelevant or fabricated citations; 1 for a correct citation-free abstention; otherwise 0.
- notes: include any unsupported, contradictory or misleading claims. Do not rely only on automated slots.

Quality gates are provisional, chosen for this small MVP benchmark, not an industry benchmark. Run review once all 26 rows are graded. Held-out hybrid-rerank Recall@5 >= 0.8 and MRR@5 >= 0.6, answer proxy pass >= 0.8, correct abstention >= 0.8, all six real planner selections correct, held-out human relevance and groundedness >= 0.8, human citation correctness 1.0 and no forbidden answer. Failed or incomplete live runs must be investigated rather than silently dropping failures. A new independent held-out set is needed if tuning against these results.

## Step 4: Regression

Pinned baseline records the existing three versioned prompt fingerprints, all three read-only tool schema fingerprints and report prompt v2. Offline tests cover prompt evidence separation and invalid/unauthorized planner responses. Actual run executes six real synthetic planner choices (two search, two summary, two report), not write tools. This validates selection, not execution of the selected tools; Phase 10 already verified real workflow execution. Intentional prompt updates require explicit baseline review/versioning; do not refresh the baseline solely to make tests pass.

## Step 5: Langfuse, tokens, estimated cost

Langfuse is optional until explicit --trace consent; only approved cloud endpoints or loopback URL are accepted. Install backend/requirements-phase11.in (Langfuse Python SDK v5, suitable for Langfuse Cloud or v4 server). Set LANGFUSE_BASE_URL, LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY in the process environment, never print them or commit them. No prompt, source contents, answer, email, workspace/user ID or exception traceback is submitted. The trace contains case ID, operation, model, count, latency, token usage, estimated cost when known and planner selection. SDK flush and captured trace IDs do not prove server delivery: confirm them in the Langfuse UI.

The optional price schedule is in USD per 1M input/output tokens. The example GPT-OSS-120B standard list rates (not free-tier bills) were checked against https://console.groq.com/docs/model/openai%2Fgpt-oss-120b. Actual charge depends on free-tier availability, cached-token treatment, discounts, contracts, and provider billing; check your account and current terms. Unknown prices/tokens produce null estimates, not invented zero costs. Aggregate includes missing-token and missing-price counters. Failed calls can consume tokens; failed/invalid calls without usable metadata are not included in known subtotal. Existing application records for the evaluation workspace, if any, are reported separately (maximum 1,000). No billing database writes or secret changes.

## Step 6: Benchmark

Default two repeated runs of all 26 queries for four modes, 208 measured retrieval operations, four warmups separate. Rotate modes deterministically; record service+rerank latency (does not include additional fixture guard or trace export), mean/p50/p95 (nearest-rank)/max, counts and retrieval scores. Grounded-answer wall latency and provider latency are separate. Compare quality and latency jointly; use held-out results without claiming the synthetic benchmark is representative of all enterprise workloads. P95 on small samples is noisy; no concurrency/load claims. Reports retain hashes, package versions, mode parameters, prompt fingerprints, provider model/settings, and timestamps. The actual outputs remain under a user-specified local reports directory.

## Windows workflow

Run from project root with .venv active and backend + Docker worker running. After installation of all six steps:
- python scripts/phase11_eval.py dataset
- python -m pip install -r backend/requirements-phase11.in
- python -m pip check
- python scripts/phase11_eval.py seed --manifest <local-manifest-path>
- Confirm nine READY files in the new workspace. If seed timed out after all uploads, wait for the existing worker; do not run seed on the same manifest. If seed interrupted during uploads, create a new manifest and fresh synthetic workspace; the earlier partial fixture is not deleted automatically.
- python scripts/phase11_eval.py run --manifest <local-manifest-path> --out <report-dir> --repeats 2 --allow-provider --trace --prices evaluation/prices.example.json
- Live calls are paced by default (8 seconds between cases, configurable via --pause-seconds 0-60). If rate limits or network errors occur, the report remains partial; inspect error codes, do not bypass data isolation or model validation. A fresh run uses a new unique output folder.
- Review human_review.csv using a spreadsheet with text columns preserved, or a CSV editor. Then python scripts/phase11_eval.py review --run-dir <actual-run-folder>
- Confirm trace IDs appear in Langfuse (generation usage/known estimate as applicable; metadata only).
- Run scripts/verify_phase11.ps1 and review git status.

A local-only retrieval run omits --allow-provider and --trace; it is not full live sign-off. A successful measurement is not a quality or telemetry-delivery sign-off. Keep reports outside repository or untracked until deliberately reviewed. No credentials, raw .env, actual private records or Langfuse secrets should be shared.
