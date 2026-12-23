"""Verify the actual Redis Lua counter and expiry without touching other keys."""

import os
from uuid import uuid4

import pytest

from app.core.auth_rate_limit import RateLimited, consume, get_rate_redis

pytestmark = pytest.mark.skipif(
    os.getenv("WORKSPHERE_RUN_REDIS_TESTS") != "1",
    reason="Explicit Redis test opt-in required",
)


def test_real_redis_atomic_limit_and_ttl():
    client = get_rate_redis()
    key = f"worksphere:auth:rate:test:{uuid4().hex}"
    try:
        assert client.ping()
        consume(client, key, maximum=2, seconds=60)
        consume(client, key, maximum=2, seconds=60)
        with pytest.raises(RateLimited):
            consume(client, key, maximum=2, seconds=60)
        assert int(client.get(key)) == 3
        assert 0 < client.ttl(key) <= 60
    finally:
        client.delete(key)
