# Phase 8 Steps 1–3 — Provider-independent LLM foundation

Baseline: Phase 7 commit 49b5896. This session implements P08-S01, P08-S02 and
P08-S03 without changes to existing routes, database models, frontend, ingestion
worker, Compose services, or persistent volumes. Apply the installer in order.

## P08-S01 — Free-first provider selection and secure configuration

Hosted candidate: Groq GPT-OSS 20B, model ID openai/gpt-oss-20b. A 120B model ID
is also allowed, but not automatically chosen. Check the account's Free Plan
and current model availability/limits before using it. The program cannot
determine billing status. Never configure paid access for the no-cost MVP.

Alternate: local Ollama with qwen2.5:1.5b (small smoke-test model) or qwen2.5:7b
if hardware permits. The local model has no provider API fee and does not
require a Groq account. Model quality and inference latency require evaluation.
Hosted requests transmit content to Groq. Use only synthetic/nonconfidential
inputs until an appropriate privacy/data governance policy is established.
Configure data controls in the provider account where applicable. See:
https://console.groq.com/docs/rate-limits
https://console.groq.com/docs/your-data
https://console.groq.com/docs/reasoning
https://docs.ollama.com/
https://ollama.com/library/qwen2.5

Merge docs/PHASE8_LLM.env.example settings into the root .env, replacing old
LLM values. It supersedes the earlier LLM placeholder section of .env.example.
Do not overwrite the existing .env. Never commit a credential. Default is
disabled; Groq explicitly needs cloud opt-in and a secret. Local endpoint is
fixed to loopback and model IDs are allowlisted. No redirects, automatic
fallback, arbitrary provider base URL, or environment-proxy routing.

## P08-S02 — Provider-independent service

Internal message DTOs support a system message followed by alternating user
and assistant turns, ending with user. Internal character budget is 12000
and response byte budget 512 KiB. These are defensive bounds, not exact model
token-count checks. Model-specific context budgeting belongs to Phase 9.

LLMService.generate takes a validated GenerationRequest and returns
GenerationResult with configured provider/model, final-answer content,
finish reason (stop or length), measured latency, request UUID and optional
provider-reported token counts. Missing usage is None, never invented. A length
finish is explicitly marked incomplete; downstream validation must not
persist it as a completed answer. No private reasoning fields are returned.

The protocol has two HTTP implementations: Groq chat completions and
Ollama native chat. The service does not import a provider SDK. HTTP status,
timeout and malformed payload errors become stable, safe error codes.
Connect/read/write/pool timeout applies; it is not a total generation deadline.
Only a single provider attempt occurs here; bounded retries and accounting
persistence are part of P08-S06. No public generation API in this session.

## P08-S03 — Prompt registry

Immutable registry includes general_chat:v1, grounded_answer:v1 and
retrieval_query:v1. Each includes a SHA-256 fingerprint of the versioned
system instructions and declared input format. Changes to system instructions
OR rendering contract require a new version. General responses never claim
workspace access. Grounded render accepts at most five already-authorized
Evidence objects and assigns S1...S5. History is bounded to five turn pairs.
Evidence/queries remain untrusted user-role data; prompt separation is defense
in depth, not a prompt-injection guarantee. No retrieval or citation correctness
validation is implemented yet. Never pass unauthorized documents to render.
Retrieval-query template is reserved for Phase 9.

## Verification

Run python scripts/phase8_llm.py config, prompts, and smoke from project root.
Only smoke makes one real provider call; it uses a fixed synthetic question.
No secrets, document content, database or real user history is read by the
smoke test. It checks real response shape and stop, not semantic quality.
New tests: 14 config, 23 service, 16 prompt tests; all use fake settings or
mock HTTP responses, no external API calls. New backend dependency httpx
is explicitly pinned to the existing environment's HTTP client version.
The next session adds structured answer validation, SSE/conversations,
and persistent token accounting, timeouts/retry policy. Phase 9 adds retrieval.
