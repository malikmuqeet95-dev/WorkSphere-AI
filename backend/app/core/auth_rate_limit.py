"""Shared fixed-window limits; atomic increment/expiry and fail closed."""

import hmac
from functools import lru_cache
from hashlib import sha256

from redis import Redis
from redis.exceptions import RedisError

from app.core.auth_config import AuthSettings
from app.core.http_auth_config import HttpAuthSettings, get_http_auth_settings


class RateLimited(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = retry_after


class RateUnavailable(Exception):
    pass


# Redis executes each script atomically. Every created counter gets a TTL.
LUA = """
local count = redis.call('INCR', KEYS[1])
if count == 1 or redis.call('TTL', KEYS[1]) < 0 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return {count, redis.call('TTL', KEYS[1])}
"""


def make_redis(settings: HttpAuthSettings) -> Redis:
    secret = settings.redis_password
    password = secret.get_secret_value() if secret else None
    config = dict(socket_connect_timeout=2, socket_timeout=2, password=password)
    url = settings.auth_rate_redis_url or settings.redis_url
    if url:
        return Redis.from_url(url.get_secret_value(), **config)
    return Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=settings.redis_db,
        **config,
    )


@lru_cache(maxsize=1)
def get_rate_redis() -> Redis:
    try:
        return make_redis(get_http_auth_settings())
    except (ValueError, RedisError):
        raise RateUnavailable() from None


def counter_key(settings: AuthSettings, dimension: str, identity: str) -> str:
    key = settings.auth_jwt_secret.get_secret_value().encode()
    digest = hmac.new(key, identity.encode(), sha256).hexdigest()
    return f"worksphere:auth:rate:v1:{dimension}:{digest}"


def consume(client: Redis, key: str, *, maximum: int, seconds: int) -> None:
    try:
        count, ttl = client.eval(LUA, 1, key, seconds)
        if type(count) is not int or type(ttl) is not int or count < 1 or ttl < 0:
            raise ValueError("Invalid rate-store result")
    except (RedisError, ValueError, TypeError):
        raise RateUnavailable() from None
    if count > maximum:
        raise RateLimited(max(1, ttl))


def enforce(client, settings, *, action: str, ip: str, email: str | None = None):
    if action == "register":
        consume(
            client, counter_key(settings, "register-ip", ip), maximum=5, seconds=3600
        )
    elif action == "login":
        consume(client, counter_key(settings, "login-ip", ip), maximum=5, seconds=60)
        if email is not None:
            consume(
                client,
                counter_key(settings, "login-account", email),
                maximum=5,
                seconds=60,
            )
    elif action in {"refresh", "logout"}:
        consume(
            client, counter_key(settings, f"{action}-ip", ip), maximum=30, seconds=60
        )
    else:
        raise ValueError("Unknown rate limit action")
