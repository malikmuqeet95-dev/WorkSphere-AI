"""Compile and inspect the ORM catalog; do not connect to any database."""

import re
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.db.base import Base
from app.models.registry import ALL_MODELS
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SAWarning
from sqlalchemy.orm import configure_mappers
from sqlalchemy.schema import CreateIndex, CreateTable

EXPECTED = (
    "users",
    "workspaces",
    "workspace_members",
    "refresh_tokens",
    "documents",
    "document_chunks",
    "ingestion_jobs",
    "conversations",
    "messages",
    "message_citations",
    "agent_runs",
    "agent_approvals",
    "internal_requests",
    "llm_usage_events",
    "audit_logs",
)


def main() -> int:
    print("=" * 60)
    print("WORKSPHERE AI - PHASE 4 STEP 3 MODEL VERIFICATION")
    print("=" * 60)
    with warnings.catch_warnings():
        warnings.simplefilter("error", SAWarning)
        configure_mappers()

    tables = Base.metadata.tables
    if set(tables) != set(EXPECTED) or len(ALL_MODELS) != 15:
        raise RuntimeError(f"Unexpected model registry: {list(tables)}")
    dialect = postgresql.dialect()
    totals = {
        "columns": 0,
        "foreign_keys": 0,
        "unique": 0,
        "checks": 0,
        "indexes": 0,
        "relationships": 0,
    }
    for model in ALL_MODELS:
        table = model.__table__
        str(CreateTable(table).compile(dialect=dialect))
        for index in table.indexes:
            str(CreateIndex(index).compile(dialect=dialect))
        totals["columns"] += len(table.columns)
        totals["foreign_keys"] += sum(
            isinstance(c, ForeignKeyConstraint) for c in table.constraints
        )
        totals["unique"] += sum(
            isinstance(c, UniqueConstraint) for c in table.constraints
        )
        totals["checks"] += sum(
            isinstance(c, CheckConstraint) for c in table.constraints
        )
        totals["indexes"] += len(table.indexes)
        totals["relationships"] += len(model.__mapper__.relationships)
        print(
            f"[PASS] {model.__name__:19} {table.name:22} {len(table.columns)} columns"
        )
    # This is a separate architecture register check, not a full design audit.
    docs = ROOT / "docs"
    patterns = {
        "DATABASE_SCHEMA.md": (r"^### DB-\d{3}:", 15),
        "API_CONTRACTS.md": (r"^- \*\*API-[A-Z]+-\d{3}\*\*", 40),
        "FUNCTIONAL_REQUIREMENTS.md": (r"^-\s+\*\*FR-[A-Z]+-\d{3}\*\*", 80),
        "NON_FUNCTIONAL_REQUIREMENTS.md": (r"^-\s+\*\*NFR-[A-Z]+-\d{3}\*\*", 40),
        "FUTURE_BACKLOG.md": (r"^-\s+\[[ xX]\]\s+\*\*FB-\d{3}\*\*", 21),
        "MASTER_ROADMAP.md": (r"^-\s+\*\*P\d{2}-S\d{2}\*\*", 84),
        "ACCEPTANCE_CRITERIA.md": (r"^-\s+\[[ xX]\]\s+\*\*AC-\d{3}\*\*", 25),
    }
    for name, (pattern, expected) in patterns.items():
        actual = len(
            re.findall(
                pattern, (docs / name).read_text(encoding="utf-8-sig"), re.MULTILINE
            )
        )
        if actual != expected:
            raise RuntimeError(f"{name}: expected {expected}, found {actual}")
        print(f"[PASS] {name}: {actual}/{expected}")
    sql = (docs / "API_CONTRACTS.md").read_text(encoding="utf-8-sig")
    routes = re.findall(
        r"^- \*\*API-[A-Z]+-\d{3}\*\* \| (\w+) \| (\S+) \|", sql, re.MULTILINE
    )
    if len(routes) != 40 or len(set(routes)) != 40:
        raise RuntimeError("API routes missing or duplicated")
    print("[PASS] 40 unique method/path pairs")
    print(f"Models: {len(ALL_MODELS)}")
    for label, value in totals.items():
        print(f"{label}: {value}")
    print("PostgreSQL DDL compilation: PASS")
    print("Live DB DDL and constraint enforcement: NOT RUN (Step 4)")
    print("[SUCCESS] Phase 4 Step 3 offline checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
