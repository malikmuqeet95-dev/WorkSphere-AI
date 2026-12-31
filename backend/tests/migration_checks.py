"""Verify restored data during a migration rehearsal."""

import hashlib
import re

from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from app.db.migration_support import run_revision, verify_schema

EXPECTED = "0002_product"
HEAD = "0004_automation"


def fingerprint(engine):
    """Hash exact ordered JSONB row representations, never expose values."""
    output = {}
    with engine.connect() as conn:
        for name in sorted(set(inspect(conn).get_table_names()) - {"alembic_version"}):
            if not re.fullmatch(r"[a-z_]+", name):
                raise ValueError("Unexpected table name")
            hasher = hashlib.sha256()
            count = 0
            with conn.execution_options(yield_per=1000).execute(
                text(f'SELECT to_jsonb(t)::text FROM "{name}" t ORDER BY id')
            ) as rows:
                for (record,) in rows:
                    value = record.encode("utf-8")
                    hasher.update(len(value).to_bytes(8, "big"))
                    hasher.update(value)
                    count += 1
            output[name] = (count, hasher.hexdigest())
    return output


def current(engine):
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def verify_restore_migrations(engine):
    if current(engine) != EXPECTED:
        raise ValueError("Restore is not at the expected product revision")
    baseline = fingerprint(engine)
    if not baseline:
        raise ValueError("Restore contains no business tables")
    print(f"[PASS] Restored {len(baseline)} business tables at {EXPECTED}", flush=True)

    run_revision(engine, "upgrade", "0003_connectors")
    first = fingerprint(engine)
    if current(engine) != "0003_connectors" or set(first) != set(baseline) | {
        "connectors"
    }:
        raise ValueError("Unexpected connector migration result")
    if any(first[k] != v for k, v in baseline.items()) or first["connectors"][0]:
        raise ValueError("Connector migration did not preserve restored data")
    print("[PASS] 0003_connectors; all original table fingerprints unchanged")

    run_revision(engine, "upgrade", HEAD)
    second = fingerprint(engine)
    if current(engine) != HEAD or set(second) != set(first) | {"automations"}:
        raise ValueError("Unexpected automation migration result")
    if any(second[k] != v for k, v in first.items()) or second["automations"][0]:
        raise ValueError("Automation migration did not preserve restored data")
    print("[PASS] 0004_automation; all existing row counts and hashes unchanged")
    verify_schema(engine)
    print("[PASS] Restored-copy upgrade and schema/drift verification")
