"""Synthetic template replay with an independent role oracle and no remote effects."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import pytest
from test_lifecycle_postgres import context, create, engine

from app.agents import automation as auto
from app.agents import business
from app.agents.studio import Plan
from app.ingestion import lifecycle

assert context and engine


@pytest.mark.skipif(
    os.getenv("WORKSPHERE_RUN_DB_TESTS") != "1", reason="Disposable PostgreSQL"
)
def test_recipes(context, monkeypatch):
    factory, store, index, uid, wid = context
    ids = []
    for days in [30, 60]:
        did, jid = create(context, f"Notice period: {days} days".encode())
        assert lifecycle.run_job(jid) == "SUCCEEDED"
        ids.append(did)
    monkeypatch.setattr(
        business, "deliver", lambda *_: pytest.fail("Unexpected delivery")
    )
    cases = [
        (
            "Employee onboarding",
            "input search analysis report approval internal",
            "OKDBWW",
        ),
        ("HR policy research", "input search agent report", "OKDB"),
        ("IT support request", "input approval internal", "OWW"),
        ("Document summarization", "input analysis", "OD"),
        ("Business report generation", "input search analysis report", "OKDB"),
        ("Contract comparison", "input search analysis report", "OKDB"),
        (
            "Weekly operational reporting",
            "input search agent report approval notification",
            "OKDBWW",
        ),
    ]
    results = []
    for name, steps, expected in cases:
        with factory() as db, db.begin():
            channel = None
            if "notification" in steps:
                channel = auto.add(
                    db,
                    wid,
                    uid,
                    "channel",
                    "ACTIVE",
                    dict(provider="slack", destination="C0000001"),
                ).id
            plan = Plan(
                name=name,
                documents=ids if "search" in steps else ids[:1],
                channel=channel,
                compare=name == "Contract comparison",
                nodes=[dict(op=o) for o in ("start " + steps + " end").split()],
            )
            version = auto.add(
                db,
                wid,
                uid,
                "version",
                "PUBLISHED",
                {"plan": plan.model_dump(mode="json")},
            )
            row = auto.enqueue(
                db,
                wid,
                uid,
                auto.Launch(
                    version=version.id, instruction="Review the policies", key=uuid4()
                ),
            )
            rid = row.id
        start = perf_counter()
        auto.process(factory, wid, uid, rid)
        with factory() as db:
            r = db.get(auto.Row, rid)
            trace = r.data["trace"]
            assert "".join(t["agent"][0] for t in trace) == "O" + expected + "O", r.data
            output = r.data["output"]
            if "search" in steps:
                assert [f["source"]["document_id"] for f in output["findings"]] == list(
                    map(str, ids)
                )
                assert (
                    output["report"]
                    and "30" in output["report"]["summary"]
                    and "60" in output["report"]["summary"]
                )
            if plan.compare:
                assert "1 possible conflicts" in output["text"]
            assert r.status == ("PENDING" if "approval" in steps else "COMPLETED")
            status = r.status
            if "internal" in steps:
                status = auto.decide(
                    factory, wid, uid, rid, "approve", r.data["digest"]
                )
                assert status == "COMPLETED"
            results.append(
                dict(
                    name=name,
                    status=status,
                    ms=round(1000 * (perf_counter() - start), 2),
                    sequence=[t["agent"] for t in trace],
                    tools=sum(t["calls"] for t in trace),
                    sources=len(output["findings"]),
                )
            )
    if out := os.getenv("WS_STUDIO_EVAL"):
        Path(out).write_text(
            json.dumps(dict(utc=datetime.now(UTC).isoformat(), runs=results), indent=2),
            encoding="utf8",
        )
