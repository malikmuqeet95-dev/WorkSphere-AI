"""Explicit isolated Redis smoke. Use only with a disposable loopback broker."""

import os
import time
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_lifecycle_postgres import context, engine

from app.agents import automation as auto
from app.agents import schedules
from app.agents.studio import Plan
from app.db import session

assert context and engine


@pytest.mark.skipif(
    os.getenv("WORKSPHERE_RUN_DB_TESTS") != "1" or os.getenv("WS_BROKER_SMOKE") != "1",
    reason="Explicit isolated worker required",
)
def test_worker(context, monkeypatch):
    from celery.contrib.testing.worker import start_worker

    from app.ingestion.settings import broker_url
    from app.ingestion.tasks import automation_task, celery_app

    assert broker_url() == "redis://127.0.0.1:56389/1"
    assert celery_app.conf.broker_url == broker_url()
    factory, _, _, uid, wid = context
    monkeypatch.setattr(session, "get_session_factory", lambda: factory)
    queue = "studio-smoke-" + uuid4().hex
    with factory() as db, db.begin():
        plan = Plan(
            name="Synthetic worker",
            nodes=[dict(op=n) for n in "start input approval internal end".split()],
        )
        v = auto.add(
            db, wid, uid, "version", "PUBLISHED", {"plan": plan.model_dump(mode="json")}
        )
        rule = schedules.Schedule(
            version=v.id, instruction="Synthetic protected request", trigger="daily"
        )
        auto.add(
            db,
            wid,
            uid,
            "schedule",
            "ENABLED",
            dict(rule=rule.model_dump(mode="json")),
            due=auto.now() - timedelta(seconds=2),
        )
    assert celery_app.conf.beat_schedule["automation"]["task"] == automation_task.name
    with start_worker(
        celery_app,
        pool="solo",
        perform_ping_check=False,
        queues=[queue],
        shutdown_timeout=30,
    ):
        for _ in range(3):
            automation_task.apply_async(queue=queue)
        for _ in range(90):
            with factory() as db:
                runs = db.scalars(
                    select(auto.Row).where(
                        auto.Row.workspace_id == wid, auto.Row.kind == "run"
                    )
                ).all()
                if len(runs) == 1 and runs[0].status == "PENDING":
                    break
            time.sleep(0.5)
        else:
            pytest.fail("No pending approval after delivery")
    with factory() as db:
        runs = db.scalars(
            select(auto.Row).where(auto.Row.workspace_id == wid, auto.Row.kind == "run")
        ).all()
        assert (
            len(runs) == 1
            and runs[0].status == "PENDING"
            and runs[0].data["attempt"] == 1
        )
        print("Daily trigger, three Redis deliveries, one run paused for approval")
