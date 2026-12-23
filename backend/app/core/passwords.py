"""Password hashing using Argon2id.

Expensive work must be rate-limited at HTTP boundary.
"""

from functools import lru_cache
from secrets import token_urlsafe

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError

_HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, type=Type.ID)


def hash_password(password: str) -> str:
    return _HASHER.hash(password)


def verify_password(password: str, encoded: str) -> bool:
    if not encoded.startswith("$argon2id$"):
        return False
    try:
        return _HASHER.verify(encoded, password)
    except (InvalidHashError, VerificationError):
        return False


def needs_rehash(encoded: str) -> bool:
    return _HASHER.check_needs_rehash(encoded)


@lru_cache(maxsize=1)
def dummy_hash() -> str:
    # Run a real verification for missing accounts without a reusable user password.
    return hash_password(token_urlsafe(48))
