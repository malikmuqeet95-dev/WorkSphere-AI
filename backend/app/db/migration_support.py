"""Shared migration and opt-in local database verification utilities."""

from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    UniqueConstraint,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool

from alembic import command
from app.db import session as db_session
from app.db.base import Base
from app.models.registry import ALL_MODELS

BACKEND = Path(__file__).resolve().parents[2]
REVISION = "0004_automation"
METADATA_TABLES = frozenset(model.__tablename__ for model in ALL_MODELS)


def project_engine() -> Engine:
    # Reuse Step 2's lazy engine or conventional engine variable.
    getter = getattr(db_session, "get_engine", None)
    engine = getter() if callable(getter) else getattr(db_session, "engine", None)
    if not isinstance(engine, Engine) or engine.dialect.name != "postgresql":
        raise RuntimeError("Expected app.db.session synchronous PostgreSQL engine")
    return engine


def migration_config(connection=None) -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def require_local_dev(engine: Engine) -> None:
    if engine.url.database != "worksphere" or engine.url.host not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        raise RuntimeError("Phase 4 verification requires local worksphere database")


def preflight(engine: Engine) -> str:
    """Permit an empty app database or a recognized Alembic revision."""
    require_local_dev(engine)
    with engine.connect() as conn:
        if conn.dialect.default_schema_name != "public":
            raise RuntimeError("Expected default schema public")
        names = set(inspect(conn).get_table_names())
        revision = MigrationContext.configure(conn).get_current_revision()
        if not names and revision is None:
            print("[PASS] Empty local worksphere database; migration can proceed")
            return "empty"
        connected = (METADATA_TABLES - {"automations"}) | {"alembic_version"}
        if names == connected and revision == "0003_connectors":
            return "connected"
        product = connected - {"connectors"}
        if names == product and revision == "0002_product":
            return "product"
        legacy = product - {"feedback", "invitations"}
        if names == legacy and revision == "0001_phase4":
            print("[PASS] MVP schema recognized for product upgrade")
            return "legacy"
        if names == METADATA_TABLES | {"alembic_version"} and revision == REVISION:
            print("[PASS] Product revision already installed; upgrade is idempotent")
            return "head"
        raise RuntimeError(
            "Unexpected schema or migration revision. Stop; do not drop "
            "or stamp tables."
        )


def verify_schema(engine: Engine) -> None:
    """Check real table/column/constraint/index names and Alembic drift."""
    with engine.connect() as conn:
        inspector = inspect(conn)
        assert set(inspector.get_table_names()) == METADATA_TABLES | {"alembic_version"}
        assert MigrationContext.configure(conn).get_current_revision() == REVISION
        for name in sorted(METADATA_TABLES):
            table = Base.metadata.tables[name]
            columns = {c["name"]: c for c in inspector.get_columns(name)}
            assert set(columns) == set(table.columns.keys()), name
            assert all(columns[c.name]["nullable"] == c.nullable for c in table.c), name
            assert inspector.get_pk_constraint(name)["constrained_columns"] == ["id"]
            for cls, getter in (
                (CheckConstraint, inspector.get_check_constraints),
                (ForeignKeyConstraint, inspector.get_foreign_keys),
                (UniqueConstraint, inspector.get_unique_constraints),
            ):
                expected = {c.name for c in table.constraints if isinstance(c, cls)}
                actual = {c["name"] for c in getter(name)}
                assert expected == actual, (name, cls.__name__, expected ^ actual)
            actual_indexes = {
                i["name"]
                for i in inspector.get_indexes(name)
                if not i.get("duplicates_constraint")
            }
            assert actual_indexes == {i.name for i in table.indexes}, name
            print(f"[PASS] {name}: live columns, PK, FK, unique, checks and indexes")
        command.check(migration_config(conn))
    print(
        "[SUCCESS] Product business tables + alembic_version; revision and"
        " drift checks passed"
    )


@contextmanager
def temporary_database(source: Engine):
    """Create/drop ONLY a random new dev test database; never downgrade main."""
    require_local_dev(source)
    name = f"worksphere_p04_{uuid4().hex}"
    admin = create_engine(source.url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    test_engine = None
    created = False
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{name}"'))
        created = True
        print(f"[INFO] Disposable database created: {name}")
        test_engine = create_engine(source.url.set(database=name), poolclass=NullPool)
        yield test_engine
    finally:
        if test_engine is not None:
            test_engine.dispose()
        try:
            if created:
                with admin.connect() as conn:
                    conn.execute(text(f'DROP DATABASE "{name}"'))
                print(f"[PASS] Disposable database removed: {name}")
        finally:
            admin.dispose()


def run_revision(engine: Engine, direction: str, revision: str) -> None:
    with engine.begin() as conn:
        cfg = migration_config(conn)
        if direction == "upgrade":
            command.upgrade(cfg, revision)
        elif direction == "downgrade":
            if not (engine.url.database or "").startswith("worksphere_p04_"):
                raise RuntimeError("Downgrade restricted to disposable database")
            command.downgrade(cfg, revision)
        else:
            raise ValueError("Unknown migration direction")


def verify_cycle(source: Engine) -> None:
    with temporary_database(source) as engine:
        run_revision(engine, "upgrade", "head")
        verify_schema(engine)
        run_revision(engine, "downgrade", "base")
        with engine.connect() as conn:
            assert not (set(inspect(conn).get_table_names()) - {"alembic_version"})
            assert MigrationContext.configure(conn).get_current_revision() is None
        print("[PASS] Downgrade to base on disposable database")
        run_revision(engine, "upgrade", "head")
        verify_schema(engine)
    print(
        "[SUCCESS] Upgrade -> downgrade -> upgrade verified without touching main data"
    )
