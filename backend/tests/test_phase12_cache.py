"""Candidate cache invariants and actual orchestration hit/miss behavior."""

from uuid import uuid4

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.retrieval.common import Candidate
from app.schemas.phase9 import SearchRequest
from app.security.search_cache import TTL_SECONDS, CandidateCache, cache_key, parse_rows

SECRET = b"s" * 64


class FakeRedis:
    def __init__(self):
        self.items = {}
        self.failed = False

    def get(self, key):
        if self.failed:
            raise RedisConnectionError("synthetic")
        return self.items.get(key)

    def set(self, key, value, *, ex):
        if self.failed:
            raise RedisConnectionError("synthetic")
        assert ex == TTL_SECONDS
        self.items[key] = value


@pytest.fixture
def setup():
    return (
        FakeRedis(),
        uuid4(),
        uuid4(),
        uuid4(),
        SearchRequest(query="private phrase", mode="hybrid"),
    )


def test_opaque_and_scoped_key(setup):
    _, actor, wid, doc, req = setup
    key = cache_key(SECRET, actor, wid, {doc: 1}, req)
    assert "private phrase" not in key and str(actor) not in key and str(wid) not in key
    for change in [
        (uuid4(), wid, {doc: 1}, req),
        (actor, uuid4(), {doc: 1}, req),
        (actor, wid, {doc: 2}, req),
        (actor, wid, {doc: 1}, req.model_copy(update={"mode": "dense"})),
        (actor, wid, {doc: 1}, req.model_copy(update={"query": "other"})),
        (actor, wid, {doc: 1}, req.model_copy(update={"limit": 3})),
    ]:
        assert cache_key(SECRET, *change) != key


def test_cache_ttl_roundtrip_and_no_text(setup):
    redis, actor, wid, doc, req = setup
    cache = CandidateCache(redis, SECRET, actor, wid, {doc: 1}, req)
    hit = Candidate(uuid4(), doc, 1, 0, -0.15)
    assert cache.get() is None
    cache.put([hit], [hit])
    assert cache.get() == ([hit], [hit])
    assert b"private phrase" not in redis.items[cache.key]
    assert b"source text" not in redis.items[cache.key]


def test_tamper_replay_and_no_cache_on_outage(setup):
    redis, actor, wid, doc, req = setup
    cache = CandidateCache(redis, SECRET, actor, wid, {doc: 1}, req)
    hit = Candidate(uuid4(), doc, 1, 0, 0.3)
    cache.put([hit], [])
    raw = redis.items[cache.key]
    other = CandidateCache(redis, SECRET, actor, uuid4(), {doc: 1}, req)
    redis.items[other.key] = raw
    assert other.get() is None
    redis.items[cache.key] = raw + b"changed"
    assert cache.get() is None
    redis.failed = True
    assert cache.get() is None
    cache.put([hit], [])


@pytest.mark.parametrize(
    "mutate",
    ["foreign", "generation", "duplicate", "nan", "negative_index", "too_many"],
)
def test_candidate_cache_rejects_invalid_rows(mutate):
    doc, chunk = uuid4(), uuid4()
    row = [str(chunk), str(doc), 1, 0, 0.8]
    rows = [row]
    if mutate == "foreign":
        row[1] = str(uuid4())
    elif mutate == "generation":
        row[2] = 2
    elif mutate == "duplicate":
        rows *= 2
    elif mutate == "nan":
        row[4] = float("nan")
    elif mutate == "negative_index":
        row[3] = -1
    else:
        rows *= 61
    with pytest.raises(ValueError):
        parse_rows(rows, {doc: 1})


def test_live_orchestration_always_rechecks_authorization(monkeypatch, setup):
    from app.services import retrieval

    redis, actor, wid, doc, req = setup
    cache = CandidateCache(redis, SECRET, actor, wid, {doc: 1}, req)
    hit = Candidate(uuid4(), doc, 1, 0, 0.3)
    cache.put([hit], [])
    calls = []
    monkeypatch.setattr(
        retrieval, "ready_scope", lambda *a: calls.append("authorize") or {doc: 1}
    )
    monkeypatch.setattr(retrieval, "open_cache", lambda *a: cache)
    monkeypatch.setattr(
        retrieval, "VectorIndex", lambda: pytest.fail("cache hit touched vector store")
    )

    def revalidate(db, user, ws, dense, sparse):
        calls.append("revalidate")
        assert (user, ws) == (actor, wid)
        assert dense == [hit]
        return {}, [], []  # relational source was deleted; stale hit not exposed

    monkeypatch.setattr(retrieval, "authorized_rows", revalidate)
    assert retrieval.search(None, actor, wid, req).count == 0
    assert calls == ["authorize", "revalidate"]


def test_real_redis_candidate_cache():
    import os

    from app.core.auth_rate_limit import get_rate_redis

    if os.getenv("WORKSPHERE_RUN_REDIS_TESTS") != "1":
        pytest.skip("Explicit real Redis opt-in")
    client = get_rate_redis()
    doc = uuid4()
    c = CandidateCache(
        client, SECRET, uuid4(), uuid4(), {doc: 1}, SearchRequest(query="synthetic")
    )
    try:
        h = Candidate(uuid4(), doc, 1, 0, 0.3)
        c.put([h], [])
        assert c.get() == ([h], [])
        assert 0 < client.ttl(c.key) <= TTL_SECONDS
    finally:
        client.delete(c.key)
