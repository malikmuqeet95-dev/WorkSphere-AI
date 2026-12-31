"""Offline migration planning and fingerprint gates, no live database writes."""

from io import StringIO

import migration_checks
import pytest

from alembic import command
from app.db.migration_support import migration_config


def test_upgrade_sql_additive():
    cfg = migration_config()
    out = StringIO()
    cfg.output_buffer = out
    command.upgrade(cfg, "0002_product:0004_automation", sql=True)
    sql = out.getvalue().lower()
    assert "create table connectors" in sql
    assert "create table automations" in sql
    assert "create index ix_automation_due" in sql
    assert "drop table" not in sql and "delete from" not in sql
    assert "alter table" not in sql
    assert "version_num='0004_automation'" in sql


@pytest.fixture
def drill():
    return migration_checks


def test_reject_wrong_source_revision(drill, monkeypatch):
    monkeypatch.setattr(drill, "current", lambda _: "0004_automation")
    monkeypatch.setattr(
        drill, "run_revision", lambda *_: pytest.fail("Unexpected upgrade")
    )
    with pytest.raises(ValueError, match="expected product"):
        drill.verify_restore_migrations(object())


def test_reject_changed_restored_rows(drill, monkeypatch):
    revisions = iter(["0002_product", "0003_connectors"])
    hashes = iter(
        [
            {"users": (2, "original")},
            {"users": (2, "changed"), "connectors": (0, "empty")},
        ]
    )
    monkeypatch.setattr(drill, "current", lambda _: next(revisions))
    monkeypatch.setattr(drill, "fingerprint", lambda _: next(hashes))
    monkeypatch.setattr(drill, "run_revision", lambda *_: None)
    with pytest.raises(ValueError, match="did not preserve"):
        drill.verify_restore_migrations(object())


def test_both_migrations_preserve_original(drill, monkeypatch):
    original = {"users": (2, "original"), "documents": (3, "original")}
    first = {**original, "connectors": (0, "empty")}
    second = {**first, "automations": (0, "empty")}
    revisions = iter(["0002_product", "0003_connectors", "0004_automation"])
    hashes = iter([original, first, second])
    actions = []
    monkeypatch.setattr(drill, "current", lambda _: next(revisions))
    monkeypatch.setattr(drill, "fingerprint", lambda _: next(hashes))
    monkeypatch.setattr(
        drill, "run_revision", lambda _, action, rev: actions.append((action, rev))
    )
    monkeypatch.setattr(drill, "verify_schema", lambda _: actions.append("schema"))
    drill.verify_restore_migrations(object())
    assert actions == [
        ("upgrade", "0003_connectors"),
        ("upgrade", "0004_automation"),
        "schema",
    ]
