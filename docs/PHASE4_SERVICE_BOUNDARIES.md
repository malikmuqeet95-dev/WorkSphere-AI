# Phase 4 — Service implementation boundaries

## Step 4
Initial revision 0001_phase4 embeds the table, constraint and index definitions,
not a call to mutable model metadata.create_all(). Review the revision and its
offline SQL. Apply on the empty local worksphere database only. Test upgrade,
downgrade and re-upgrade on a random disposable database on the same local
cluster. Never downgrade or stamp the main database to "fix" unexpected drift.
The database role must have CREATE DATABASE privilege for the disposable tests.
Do not grant privileges to an application production role for this exercise.

## Step 5
Workspace create + creator ADMIN + audit are one transaction. Workspace list,
details, update, membership list/add/remove are implemented as service calls.
Last active admin removal is blocked by workspace-row locking for these services.
Future account deactivation and all membership writers must respect the same
invariant. Request authentication must supply a verified actor_id separately
from JSON; it is not an identity credential. Unknown/inactive actors reject;
nonmembers receive not-found; member attempting admin action receives forbidden.
Repositories contain queries but do not own transactions. Every public service
function uses a fresh, transaction-free synchronous Session and returns Pydantic
values rather than live ORM objects. The caller closes the session.

Document registration is internal and assumes an authorized upload coordinator
has already verified and persisted the bytes under the canonical object key.
The receipt is metadata validation, not MIME sniffing or trusted storage proof.
A PostgreSQL transaction persists metadata, QUEUED ingestion job (unpublished),
and audit log. Future Phase 7 must authorize before object writes, safely
compensate storage failures/orphans, compute SHA-256 itself, and reconcile
publication with Redis/worker transport. The test fixtures simulate receipts;
no fake document file is uploaded to the real SeaweedFS bucket.
Document list/detail returns authorized metadata without storage_key. Deletion
is a durable DELETING intent with incremented generation, not actual removal;
future cleanup must fence active workers, invalidate citations, delete derived
records/objects, and reconcile retries. Retry verifies FAILED + no active job and
creates a new generation and queued job. All future worker transitions must use
compatible row locking/fencing. No direct file download, queue publish, or
document content retrieval is claimed. Workspace hard deletion remains excluded
from the 40 API contracts and existing design. Audit entries intentionally omit
secrets and raw documents. HTTP routes must wait for Phase 5 dependencies;
never temporarily expose endpoints with a caller-supplied user ID.

## Step 6
Offline tests cover validated inputs. PostgreSQL integration tests create a
fresh database on the local cluster, run migrations, and use an outer transaction
with per-service SAVEPOINTs; each fixture rolls back. Raw negative tests use
real PostgreSQL constraints. Explicit opt-in prevents accidental DB work during
ordinary unit tests. Tests check single-transaction rollback, not concurrency
under concurrent workers or real HTTP identity; those remain later verification
work. Alembic check detects supported schema differences; constraint-name
reflection and selected live negative tests supplement it. It does not prove
every CHECK expression has equivalent semantics.

## Remaining work
Authentication/RBAC route dependencies and HTTP error mapping (Phase 5);
upload verification, S3 object sequencing, queue jobs and cleanup (Phase 7);
retrieval, chat and agents in their planned phases. No changes to the 84-step
roadmap, the 120 requirement IDs, or the 40 API contracts.
