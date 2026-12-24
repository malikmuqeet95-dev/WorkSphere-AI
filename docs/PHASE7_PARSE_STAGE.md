# Phase 7 Steps 1–3: upload, jobs and parsing

Baseline: Phase 6 commit 974e417. No database migration and no paid AI API.
Upload POST uses the existing API contract (single multipart field file, 20 MiB), exclusive
multipart body limit, existing ADMIN authorization, validated filename/type/bytes, random
document id, private S3 key, SHA-256 receipt, and existing atomic document + queued job registration.
Downloads use member authorization, scoped document lookup, verified bytes, attachment and no-store.
No public bucket policy or presigned link is introduced.

The database transaction commits before publishing the UUID to Celery using Redis DB 1.
Auth rate limiting remains on its existing Redis database. The Linux Docker worker is added
via an overlay; the existing four services and their volumes are not changed.
Duplicate delivery is possible; the same scoped generation artifact is overwritten safely.
A broker failure leaves the durable queued record intact. Use the targeted replay CLI when needed.
Uncertain database commit outcomes or failed compensating deletes can leave orphaned objects.
Automatic reconciliation, leases, terminal job states, retry policy and physical deletion belong
to Step 6. Do not mark the full ingestion pipeline ready now.

Worker verifies original size and SHA, extracts bounded units with page/paragraph/table-row/
line/CSV row locators, and stores private JSON under the same workspace and generation.
A deterministic parser rejection stores FAILED in the parse artifact, with safe error code only.
The document and ingestion job remain PENDING/QUEUED, even after successful parsing, until
the full processing pipeline is connected in Steps 4–6. No Qdrant or chunk rows are written yet.
Scanned/image-only PDF OCR is not included. No real document content should be pasted into
logs or shared in chat. Use synthetic samples. The existing chat UI remains disconnected.

The bounded upload buffers a maximum of approximately 20 MiB per request plus parsing overhead;
higher concurrency and streaming upload hardening are future work, not production certification.
