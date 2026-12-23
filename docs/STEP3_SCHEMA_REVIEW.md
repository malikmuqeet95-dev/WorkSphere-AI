# WorkSphere AI — Phase 4 Step 3 physical schema review

Status: implemented in ORM source; migration and live database verification pending.
Scope: same 15 business tables, 14 phases, 84 checkpoints, 120 requirements and 21 deferred features. No paid service or new infrastructure.

## Corrected design gaps

| Item | Baseline problem | Resolution | Later verification |
|---|---|---|---|
| FR-AUTH-007 | Profile retrieval exists but update route is missing | API-AUTH-006 PATCH /auth/me; update full_name only, validate and return public profile | Phase 5 |
| UC-04 | Search tool exists but no standalone search contract | API-RAG-001 POST /workspaces/{wid}/search, active member, ranked evidence passages | Phase 9 |
| UC-08, FR-AGT-006/007 | Agent approval reserved for admins although members may approve their own proposals | Run owner with active membership and permission to execute the specific action; applies to admins and members. Admin audit is separate from private run details. | Phase 10 |

API endpoint register grows from 38 to 40; existing endpoint IDs and scope remain unchanged. No routes are implemented by this session. Existing historical Phase 2 verifier expects 38: use the new Step 3 verifier for the revised baseline.

## Physical design decisions

- Application-generated UUID primary keys, UTC-aware timestamps, PostgreSQL JSONB and named SQL constraints. The existing Base and mixins remain authoritative. All 15 mapped classes use explicit string state checks matching the existing enum values. Services may pass the existing StrEnum members where appropriate.
- SQLAlchemy ORM uses metadata_ for the attributes in DocumentChunk and AuditLog, but the database column remains metadata.
- Explicit composite foreign keys bind documents, chunks, ingestion jobs, conversations, messages, citations, approvals and internal requests to the same workspace. Foreign keys enforce relational consistency, not user permissions. Service queries must still scope by active membership and ownership. Composite relationship properties are read-only navigation; assign the foreign-key fields explicitly when creating records.
- User/workspace hard deletion is restricted. Conversations cascade to messages and citations; documents do NOT cascade to chunks/jobs. Object and vector cleanup requires an explicit deletion transaction, with citation invalidation (is_valid=false and chunk_id=NULL) before deleting chunks. The composite citation FK is RESTRICT to prevent silently preserving invalid citations or nulling a non-null workspace_id.
- Refresh tokens use family_id and rotated_from_id with a same-user/same-family self FK and unique predecessor. The auth service must lock the session/family, reject token reuse, enforce maximum session lifetime and revoke the family transactionally. Hash storage is not by itself credential security.
- Client request IDs are required UUIDs on both USER and ASSISTANT messages. Unique (conversation_id, role, client_request_id) permits exactly one message of each role per logical request. The stream service must detect conflicting content, resume/return existing results appropriately, and mark failed generations.
- Documents have index_generation. Jobs and chunks carry the generation; chunks also store embedding_version. Enforce generation matching, deterministic UUIDs, publication reconciliation, lease acquisition/renewal, fencing of writes, cache invalidation and stale-point cleanup in ingestion/retrieval services. The partial unique index permits one QUEUED/RUNNING job for a document. Never treat a database lease alone as a cross-store lock. Old citations must be invalidated if replacement chunks are removed. Keep Qdrant collection worksphere_chunks_v1; add index_generation to point payload and revalidate against PostgreSQL document/chunk records.
- Approvals store canonical action_sha256, expiration, decision reason and consumption timestamp. Expiration is REJECTED with reason EXPIRED and no actor. The owner may approve only actions authorized for their current role. Recompute hash from stored payload and verify ownership, expiry and state under a row lock; consume approval and insert the unique internal request in the same transaction. Hash presence is not proof of immutability. Do not implement external actions in v1.0.
- AgentRun.state_payload holds explicit serializable application/workflow state. REF-005 remains open for Phase 10: select and test a compatible durable LangGraph checkpointer. The 15 business tables alone do not establish LangGraph-native resume capability; if native checkpoint storage requires tables, document a separate architecture/migration change first.
- Unknown token counts/cost are nullable. 0 is not used as a stand-in for unknown. Audit logs allow nullable actors/workspaces for system events, with restricted hard deletion while references exist.

## Refinement tracking

| ID | Schema/API change in this session | Runtime work still pending |
|---|---|---|
| REF-001 | Token family, predecessor FK, uniqueness | Phase 5 rotation/reuse/revocation |
| REF-002 | Required client_request_id and per-role uniqueness | Phase 8/9 retry and stream lifecycle |
| REF-003 | Hash, expiry, decision reason, consumed_at and unique approval reference | Phase 10 transactional authorization |
| REF-004 | Generation, one active job index, publication and lease fields | Phase 7 reconciliation and worker fencing |
| REF-005 | Durable app business-state fields retained | Phase 10 LangGraph checkpointer choice and restart test |
| REF-006 | Generation and embedding_version, Qdrant payload amendment | Phase 7/9 consistency verification |
| REF-007 | Expiration and retry/error API semantics | Phase 8/10 SSE and approval tests |

## Verification boundary

Model metadata, mapper configuration, PostgreSQL DDL compilation and schema tests are in Step 3.
Physical PostgreSQL tables, Alembic upgrade/downgrade, live constraint enforcement and migration drift checks are Step 4.
RBAC, session rotation, object-store/queue workflows, retrieval, agent actions and evaluation are assigned to later phases.
The traceability register preserves all 120 IDs; this targeted review does not assert all requirements have been implemented, tested or approved.
