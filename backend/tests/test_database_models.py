"""Offline schema contract tests. No database or external services required."""

import pytest
from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex, CreateTable

from app.db.base import Base
from app.models.registry import ALL_MODELS

# Independent expected column register derived from DB-001 ... DB-015,
# plus the explicit physical refinements in docs/STEP3_SCHEMA_REVIEW.md.
COMMON = "id created_at"
TIMESTAMPS = COMMON + " updated_at"
EXPECTED = {
    "automations": TIMESTAMPS + " workspace_id owner_id kind key status data due",
    "connectors": TIMESTAMPS
    + " workspace_id owner_id provider remote_id sealed revision "
    "document_id status scheduled next_run lease failures",
    "feedback": TIMESTAMPS
    + " workspace_id message_id user_id rating category correction review",
    "users": TIMESTAMPS + " email password_hash full_name is_active",
    "workspaces": TIMESTAMPS + " name description created_by",
    "workspace_members": COMMON + " workspace_id user_id role legacy_limits",
    "invitations": COMMON
    + " workspace_id invited_by email role digest expires_at closed_at",
    "refresh_tokens": COMMON
    + " user_id token_hash family_id rotated_from_id expires_at revoked_at",
    "documents": TIMESTAMPS + " workspace_id uploaded_by filename mime_type size_bytes "
    "storage_key sha256 status index_generation series_id version is_current",
    "document_chunks": COMMON
    + " workspace_id document_id chunk_index content token_count "
    "source_locator metadata index_generation embedding_version",
    "ingestion_jobs": COMMON
    + " workspace_id document_id status attempt_count error_code "
    "error_message index_generation published_at lease_token "
    "lease_expires_at started_at finished_at",
    "conversations": TIMESTAMPS + " workspace_id user_id title",
    "messages": COMMON
    + " workspace_id conversation_id role content status client_request_id",
    "message_citations": "id workspace_id message_id chunk_id citation_index "
    "source_label source_locator is_valid",
    "agent_runs": TIMESTAMPS + " workspace_id user_id workflow_type input_payload "
    "state_payload output_payload status idempotency_key",
    "agent_approvals": COMMON
    + " workspace_id agent_run_id action_payload action_sha256 "
    "status decided_by decided_at expires_at consumed_at "
    "decision_reason",
    "internal_requests": COMMON
    + " workspace_id agent_approval_id title description status",
    "llm_usage_events": COMMON
    + " workspace_id user_id provider model operation input_tokens "
    "output_tokens latency_ms estimated_cost_usd trace_id",
    "audit_logs": COMMON
    + " workspace_id actor_user_id action resource_type resource_id metadata",
}


def test_exact_model_registry():
    assert len(ALL_MODELS) == 19
    assert set(Base.metadata.tables) == set(EXPECTED)
    assert {model.__tablename__ for model in ALL_MODELS} == set(EXPECTED)
    configure_mappers()
    assert len(Base.registry.mappers) == 19


@pytest.mark.parametrize("table_name", EXPECTED)
def test_exact_columns_and_primary_key(table_name):
    table = Base.metadata.tables[table_name]
    assert set(table.columns.keys()) == set(EXPECTED[table_name].split())
    assert list(table.primary_key.columns.keys()) == ["id"]
    assert not table.c.id.nullable
    assert table.c.id.default is not None
    if "created_at" in table.c:
        assert table.c.created_at.server_default is not None
        assert table.c.created_at.type.timezone is True
    if "updated_at" in table.c:
        assert table.c.updated_at.type.timezone is True


@pytest.mark.parametrize("table_name", EXPECTED)
def test_postgresql_ddl_compiles(table_name):
    table = Base.metadata.tables[table_name]
    dialect = postgresql.dialect()
    ddl = str(CreateTable(table).compile(dialect=dialect))
    assert "CREATE TABLE" in ddl
    assert "UUID" in ddl
    for constraint in table.constraints:
        assert constraint.name
    for index in table.indexes:
        assert index.name
        assert "CREATE" in str(CreateIndex(index).compile(dialect=dialect))


@pytest.mark.parametrize(
    ("child", "parent", "column"),
    [
        ("document_chunks", "documents", "document_id"),
        ("ingestion_jobs", "documents", "document_id"),
        ("messages", "conversations", "conversation_id"),
        ("message_citations", "messages", "message_id"),
        ("message_citations", "document_chunks", "chunk_id"),
        ("agent_approvals", "agent_runs", "agent_run_id"),
        ("internal_requests", "agent_approvals", "agent_approval_id"),
    ],
)
def test_workspace_scoped_fk(child, parent, column):
    constraints = Base.metadata.tables[child].foreign_key_constraints
    assert any(
        tuple(fk.column_keys) == ("workspace_id", column)
        and [element.target_fullname for element in fk.elements]
        == [f"{parent}.workspace_id", f"{parent}.id"]
        for fk in constraints
    )


@pytest.mark.parametrize(
    ("table_name", "columns"),
    [
        ("users", ("email",)),
        ("workspace_members", ("workspace_id", "user_id")),
        ("refresh_tokens", ("token_hash",)),
        ("refresh_tokens", ("rotated_from_id",)),
        ("documents", ("workspace_id", "sha256")),
        ("documents", ("storage_key",)),
        ("document_chunks", ("document_id", "chunk_index")),
        ("messages", ("conversation_id", "role", "client_request_id")),
        ("message_citations", ("message_id", "citation_index")),
        ("agent_runs", ("workspace_id", "user_id", "idempotency_key")),
        ("internal_requests", ("agent_approval_id",)),
    ],
)
def test_business_uniqueness(table_name, columns):
    assert any(
        isinstance(c, UniqueConstraint) and tuple(c.columns.keys()) == columns
        for c in Base.metadata.tables[table_name].constraints
    )


def test_active_ingestion_partial_unique_index():
    table = Base.metadata.tables["ingestion_jobs"]
    index = next(
        i for i in table.indexes if i.name == "uq_ingestion_jobs_active_document"
    )
    assert index.unique
    ddl = str(CreateIndex(index).compile(dialect=postgresql.dialect()))
    assert "WHERE status IN ('QUEUED', 'RUNNING')" in ddl
    assert list(index.columns.keys()) == ["document_id"]


def test_refresh_rotation_is_same_user_and_family():
    constraints = Base.metadata.tables["refresh_tokens"].foreign_key_constraints
    assert any(
        tuple(fk.column_keys) == ("user_id", "family_id", "rotated_from_id")
        and [e.target_fullname for e in fk.elements]
        == ["refresh_tokens.user_id", "refresh_tokens.family_id", "refresh_tokens.id"]
        for fk in constraints
    )


def test_reserved_metadata_name_mapping():
    models = {model.__tablename__: model for model in ALL_MODELS}
    for table_name in ("document_chunks", "audit_logs"):
        model = models[table_name]
        assert model.__mapper__.attrs["metadata_"].columns[0].name == "metadata"
        assert model.metadata is Base.metadata


def test_citations_require_valid_chunk_and_explicit_cleanup():
    table = Base.metadata.tables["message_citations"]
    assert table.c.chunk_id.nullable
    assert not table.c.workspace_id.nullable
    checks = [
        str(c.sqltext) for c in table.constraints if isinstance(c, CheckConstraint)
    ]
    assert "chunk_id IS NOT NULL OR NOT is_valid" in checks
    chunk_fk = next(
        fk for fk in table.foreign_key_constraints if "chunk_id" in fk.column_keys
    )
    assert chunk_fk.ondelete == "RESTRICT"


def test_approval_hash_and_consumption_fields():
    table = Base.metadata.tables["agent_approvals"]
    assert table.c.action_sha256.type.length == 64
    assert not table.c.action_sha256.nullable
    assert not table.c.expires_at.nullable
    assert table.c.consumed_at.nullable


def test_no_unnamed_or_duplicate_schema_object_names():
    # PostgreSQL indexes (including PK and UNIQUE backing indexes) share
    # a schema-wide namespace. Other constraints need only be table-unique.
    index_names = []
    for table in Base.metadata.tables.values():
        names = [c.name for c in table.constraints]
        assert len(names) == len(set(names))
        index_names.extend(i.name for i in table.indexes)
        index_names.extend(
            c.name for c in table.constraints if isinstance(c, UniqueConstraint)
        )
        index_names.append(table.primary_key.name)
    assert len(index_names) == len(set(index_names))
