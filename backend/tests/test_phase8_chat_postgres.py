"""Opt-in real PostgreSQL, real HTTP routing, synthetic provider and rate counter."""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.endpoints.chat import get_stream_generator
from app.api.v1.http_security import get_api_db
from app.core.auth_config import AuthSettings, get_auth_settings
from app.core.auth_rate_limit import get_rate_redis
from app.core.http_auth_config import HttpAuthSettings, get_http_auth_settings
from app.db.migration_support import project_engine, run_revision, temporary_database
from app.llm.config import LLMSettings, get_llm_settings
from app.llm.errors import LLMError
from app.llm.streaming import Delta, Finished
from app.llm.types import Usage
from app.models.entities import LLMUsageEvent, Message
from app.schemas.phase8 import SendMessage
from app.services import chat
from tests.test_phase5_api_postgres import (
    MemoryRedis,
    add_member,
    register_login,
    workspace,
)

pytestmark = pytest.mark.skipif(
    os.getenv("WORKSPHERE_RUN_DB_TESTS") != "1", reason="Explicit DB opt-in"
)


@pytest.fixture(scope="module")
def engine():
    with temporary_database(project_engine()) as db:
        run_revision(db, "upgrade", "head")
        yield db


@pytest.fixture
def ctx(engine):
    from app.main import app

    calls = []

    async def fake(settings, request):
        calls.append(request)
        yield Delta("Synthetic ")
        if request.messages[-1].content == "fail":
            raise LLMError("LLM_NETWORK")
        yield Delta("answer")
        yield Finished(Usage(input_tokens=8, output_tokens=4))

    def session():
        with Session(engine) as db:
            yield db

    original = app.dependency_overrides.copy()
    rate = MemoryRedis()
    app.dependency_overrides.update(
        {
            get_api_db: session,
            get_auth_settings: lambda: AuthSettings(
                auth_jwt_secret="s" * 80, _env_file=None
            ),
            get_http_auth_settings: lambda: HttpAuthSettings(
                auth_cookie_secure=False, _env_file=None
            ),
            get_rate_redis: lambda: rate,
            get_llm_settings: lambda: LLMSettings(
                llm_provider="groq",
                llm_allow_cloud=True,
                groq_api_key="synthetic",
                _env_file=None,
            ),
            get_stream_generator: lambda: fake,
        }
    )
    try:
        with TestClient(app, base_url="http://localhost:8000") as api:
            owner, auth = register_login(api, "ChatOwner")
            wid = workspace(api, auth)
            base = f"/api/v1/workspaces/{wid}"
            response = api.post(base + "/conversations", headers=auth, json={})
            assert response.status_code == 201, response.text
            cid = response.json()["id"]
            yield api, owner, auth, base, cid, calls
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)


def send(ctx, content="hello", request_id=None):
    api, _, auth, base, cid, _ = ctx
    return api.post(
        f"{base}/conversations/{cid}/messages/stream",
        headers=auth,
        json={"content": content, "client_request_id": str(request_id or uuid4())},
    )


def test_stream_history_and_usage(ctx, engine):
    api, _, auth, base, cid, calls = ctx
    r = send(ctx)
    assert r.status_code == 200 and "text/event-stream" in r.headers["content-type"]
    assert (
        r.text.index("event: start")
        < r.text.index("event: delta")
        < r.text.index("event: done")
    )
    assert "Synthetic " in r.text
    rows = api.get(f"{base}/conversations/{cid}/messages", headers=auth).json()["items"]
    assert [m["role"] for m in rows] == ["USER", "ASSISTANT"]
    assert rows[1]["content"] == "Synthetic answer" and rows[1]["status"] == "COMPLETED"
    summary = api.get(base + "/usage/summary", headers=auth).json()
    assert summary["input_tokens"] == 8 and summary["output_tokens"] == 4
    assert summary["event_count"] == 1 and summary["estimated_cost_usd"] is None
    assert len(calls) == 1
    with Session(engine) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(LLMUsageEvent)
                .where(LLMUsageEvent.trace_id == rows[1]["id"])
            )
            == 1
        )


def test_replay_and_conflicting_request(ctx):
    request_id = uuid4()
    assert "event: done" in send(ctx, request_id=request_id).text
    assert "event: done" in send(ctx, request_id=request_id).text
    assert send(ctx, "different", request_id).status_code == 409
    assert len(ctx[-1]) == 1


def test_failure_is_persisted_and_not_replayed(ctx):
    api, _, auth, base, cid, calls = ctx
    request_id = uuid4()
    r = send(ctx, "fail", request_id)
    assert "event: error" in r.text and "event: done" not in r.text
    rows = api.get(f"{base}/conversations/{cid}/messages", headers=auth).json()["items"]
    assert rows[-1]["status"] == "FAILED" and rows[-1]["content"] == ""
    assert send(ctx, "fail", request_id).status_code == 409
    assert (
        api.get(base + "/usage/summary", headers=auth).json()["unknown_input_events"]
        == 1
    )
    assert len(calls) == 1


def test_history_is_complete_pairs_only(ctx):
    send(ctx, "first")
    send(ctx, "fail")
    send(ctx, "second")
    request = ctx[-1][-1]
    assert [m.content for m in request.messages[1:]] == [
        "first",
        "Synthetic answer",
        "second",
    ]


def test_owner_and_member_isolation(ctx):
    api, _, auth, base, cid, _ = ctx
    other, other_auth = register_login(api, "Member")
    wid = base.split("/")[-1]
    add_member(api, auth, wid, other)
    assert api.get(f"{base}/conversations/{cid}", headers=other_auth).status_code == 404
    assert api.get(f"{base}/conversations", headers=other_auth).json()["total"] == 0
    assert api.get(base + "/usage/summary", headers=other_auth).status_code == 403
    assert api.get(f"{base}/conversations/{cid}/messages").status_code == 401
    assert (
        api.post(
            f"{base}/conversations/{cid}/messages/stream",
            headers=other_auth,
            json={"content": "x", "client_request_id": str(uuid4())},
        ).status_code
        == 404
    )


def test_rename_delete_and_cascade(ctx, engine):
    api, _, auth, base, cid, _ = ctx
    send(ctx)
    assert (
        api.patch(
            f"{base}/conversations/{cid}", headers=auth, json={"title": "Renamed"}
        ).json()["title"]
        == "Renamed"
    )
    assert api.delete(f"{base}/conversations/{cid}", headers=auth).status_code == 204
    assert api.get(f"{base}/conversations/{cid}", headers=auth).status_code == 404
    with Session(engine) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(Message)
                .where(Message.conversation_id == cid)
            )
            == 0
        )
    assert api.get(base + "/usage/summary", headers=auth).json()["event_count"] == 1


def test_active_turn_blocks_second_request_and_delete(ctx, engine):
    api, owner, auth, base, cid, _ = ctx
    from uuid import UUID

    with Session(engine) as db:
        chat.reserve(
            db,
            UUID(owner["id"]),
            UUID(base.split("/")[-1]),
            UUID(cid),
            SendMessage(content="reserved", client_request_id=uuid4()),
            True,
        )
    assert send(ctx).status_code == 409
    assert api.delete(f"{base}/conversations/{cid}", headers=auth).status_code == 409


def test_bad_validation(ctx):
    api, _, auth, base, cid, _ = ctx
    r = api.post(
        f"{base}/conversations/{cid}/messages/stream",
        headers=auth,
        json={"content": " ", "client_request_id": str(uuid4())},
    )
    assert r.status_code == 422


async def test_disconnect_marks_failed(ctx, engine):
    from uuid import UUID

    from sqlalchemy.orm import sessionmaker

    from app.api.v1.endpoints.chat import relay
    from app.models.entities import Message

    _, owner, _, base, cid, _ = ctx
    with Session(engine) as db:
        turn = chat.reserve(
            db,
            UUID(owner["id"]),
            UUID(base.split("/")[-1]),
            UUID(cid),
            SendMessage(content="cancel", client_request_id=uuid4()),
            True,
        )

    async def producer(settings, request):
        yield Delta("partial")
        yield Finished(Usage())

    settings = LLMSettings(
        llm_provider="groq",
        llm_allow_cloud=True,
        groq_api_key="synthetic",
        _env_file=None,
    )
    stream = relay(turn, settings, sessionmaker(engine), producer)
    assert "event: start" in await anext(stream)
    assert "event: delta" in await anext(stream)
    await stream.aclose()
    with Session(engine) as db:
        assert db.get(Message, turn.message_id).status == "FAILED"
        assert (
            db.scalar(
                select(func.count())
                .select_from(LLMUsageEvent)
                .where(LLMUsageEvent.trace_id == str(turn.message_id))
            )
            == 1
        )


def test_stale_lease_and_new_request(ctx, engine):
    from datetime import UTC, datetime, timedelta
    from uuid import UUID

    _, owner, _, base, cid, _ = ctx
    with Session(engine) as db:
        turn = chat.reserve(
            db,
            UUID(owner["id"]),
            UUID(base.split("/")[-1]),
            UUID(cid),
            SendMessage(content="stale", client_request_id=uuid4()),
            True,
        )
        with db.begin():
            db.get(Message, turn.message_id).created_at = datetime.now(UTC) - timedelta(
                minutes=11
            )
    assert "event: done" in send(ctx).text
    with Session(engine) as db:
        assert db.get(Message, turn.message_id).status == "FAILED"


def test_disabled_no_reservation(ctx, engine):
    from app.main import app

    app.dependency_overrides[get_llm_settings] = lambda: LLMSettings(
        llm_provider="disabled", _env_file=None
    )
    assert send(ctx).status_code == 503
    with Session(engine) as db:
        from uuid import UUID

        assert (
            db.scalar(
                select(func.count())
                .select_from(Message)
                .where(Message.conversation_id == UUID(ctx[4]))
            )
            == 0
        )


def test_chat_rate_limit(ctx):
    for _ in range(10):
        assert send(ctx).status_code == 200
    assert send(ctx).status_code == 429
    assert len(ctx[-1]) == 10
