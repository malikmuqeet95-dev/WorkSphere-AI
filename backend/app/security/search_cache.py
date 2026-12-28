"""Optional authenticated Redis candidate cache: no source text or raw query."""

import json
import logging
import math
import os
from hashlib import sha256
from hmac import compare_digest, digest
from uuid import UUID

from redis.exceptions import RedisError

from app.core.auth_config import get_auth_settings
from app.core.auth_rate_limit import RateUnavailable, get_rate_redis
from app.ingestion.embeddings import EMBEDDING_VERSION
from app.retrieval.common import MAX_CANDIDATES, Candidate

logger = logging.getLogger(__name__)
PREFIX = "worksphere:retrieval:candidates:v1:"
TTL_SECONDS = 45
MAX_BYTES = 32_768


def canonical(data):
    return json.dumps(
        data, separators=(",", ":"), sort_keys=True, allow_nan=False
    ).encode()


def cache_enabled():
    return os.environ.get("WORKSPHERE_SEARCH_CACHE_ENABLED", "0") == "1"


def cache_key(secret, actor, wid, scope, request):
    # Actor and workspace are both server-derived. Snapshot changes create a
    # different key; the old entry expires. Query is HMACed, never stored raw.
    payload = canonical(
        {
            "version": EMBEDDING_VERSION,
            "actor": str(actor),
            "workspace": str(wid),
            "scope": sorted((str(k), v) for k, v in scope.items()),
            "query": request.query,
            "mode": request.mode,
            "limit": request.limit,
        }
    )
    return PREFIX + digest(secret, b"key:" + payload, sha256).hex()


def serialize(items):
    return [
        [str(c.chunk_id), str(c.document_id), c.generation, c.chunk_index, c.score]
        for c in items
    ]


def parse_rows(rows, scope):
    if not isinstance(rows, list) or len(rows) > MAX_CANDIDATES:
        raise ValueError("Invalid cache rows")
    result = []
    seen = set()
    for row in rows:
        if not isinstance(row, list) or len(row) != 5:
            raise ValueError("Invalid cache row")
        cid, did, gen, index, score = row
        cid, did = UUID(cid), UUID(did)
        if (
            cid in seen
            or type(gen) is not int
            or scope.get(did) != gen
            or type(index) is not int
            or index < 0
            or type(score) not in (float, int)
            or not math.isfinite(score)
        ):
            raise ValueError("Invalid cache candidate")
        seen.add(cid)
        result.append(Candidate(cid, did, gen, index, float(score)))
    return result


class CandidateCache:
    def __init__(self, client, secret, actor, wid, scope, request):
        self.client = client
        self.secret = secret
        self.scope = scope
        self.mode = request.mode
        self.key = cache_key(secret, actor, wid, scope, request)

    def sign(self, payload):
        return (
            digest(self.secret, b"value:" + self.key.encode() + b":" + payload, sha256)
            .hex()
            .encode()
        )

    def get(self):
        try:
            # Redis GET is bounded by the private namespace and value-size guard.
            envelope = self.client.get(self.key)
            if envelope is None:
                return None
            if not isinstance(envelope, bytes) or len(envelope) > MAX_BYTES:
                raise ValueError
            signature, payload = envelope.split(b".", 1)
            if not compare_digest(signature, self.sign(payload)):
                raise ValueError
            parsed = json.loads(payload)
            if not isinstance(parsed, list) or len(parsed) != 2:
                raise ValueError
            dense, sparse = (parse_rows(rows, self.scope) for rows in parsed)
            if (self.mode == "dense" and sparse) or (self.mode == "sparse" and dense):
                raise ValueError
            return dense, sparse
        except (RedisError, ValueError, TypeError, AttributeError, OverflowError):
            logger.warning("Retrieval candidate cache read bypassed")
            return None

    def put(self, dense, sparse):
        try:
            payload = canonical([serialize(dense), serialize(sparse)])
            envelope = self.sign(payload) + b"." + payload
            if len(envelope) <= MAX_BYTES:
                self.client.set(self.key, envelope, ex=TTL_SECONDS)
        except (RedisError, ValueError, TypeError, AttributeError, OverflowError):
            logger.warning("Retrieval candidate cache write bypassed")


def open_cache(actor, wid, scope, request):
    if not cache_enabled() or not scope:
        return None
    try:
        return CandidateCache(
            get_rate_redis(),
            get_auth_settings().auth_jwt_secret.get_secret_value().encode(),
            actor,
            wid,
            scope,
            request,
        )
    except (RateUnavailable, RedisError, ValueError, TypeError):
        logger.warning("Retrieval candidate cache unavailable")
        return None
