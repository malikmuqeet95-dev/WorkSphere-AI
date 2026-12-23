"""Strict access JWTs and opaque refresh token utilities."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID, uuid4

import jwt

from app.core.auth_config import AuthSettings

ACCESS_SECONDS = 900
REFRESH_SECONDS = 7 * 24 * 60 * 60
ISSUER = "worksphere-ai"
AUDIENCE = "worksphere-api"
ALGORITHM = "HS256"


class InvalidToken(Exception):
    pass


def issue_access(uid: UUID, settings: AuthSettings) -> str:
    now = int(datetime.now(UTC).timestamp())
    return jwt.encode(
        {
            "sub": str(uid),
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": now,
            "nbf": now,
            "exp": now + ACCESS_SECONDS,
            "jti": str(uuid4()),
            "token_use": "access",
        },
        settings.auth_jwt_secret.get_secret_value(),
        algorithm=ALGORITHM,
    )


def decode_access(token: str, settings: AuthSettings) -> UUID:
    if not token or len(token) > 4096:
        raise InvalidToken("Invalid access token")
    try:
        data = jwt.decode(
            token,
            settings.auth_jwt_secret.get_secret_value(),
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={
                "require": [
                    "exp",
                    "iat",
                    "nbf",
                    "sub",
                    "iss",
                    "aud",
                    "jti",
                    "token_use",
                ],
                "strict_aud": True,
            },
        )
        if data["token_use"] != "access" or any(
            type(data[k]) is not int for k in ("iat", "nbf", "exp")
        ):
            raise ValueError
        if data["nbf"] != data["iat"] or data["exp"] - data["iat"] != ACCESS_SECONDS:
            raise ValueError
        UUID(data["jti"])
        return UUID(data["sub"])
    except (jwt.PyJWTError, ValueError, TypeError, AttributeError) as exc:
        raise InvalidToken("Invalid access token") from exc


def new_refresh() -> str:
    return token_urlsafe(48)


def refresh_digest(token: str) -> str:
    if (
        len(token) != 64
        or not token.isascii()
        or not all(c.isalnum() or c in "-_" for c in token)
    ):
        raise InvalidToken("Invalid refresh token")
    return sha256(token.encode("ascii")).hexdigest()


def refresh_deadline(now: datetime) -> datetime:
    return now + timedelta(seconds=REFRESH_SECONDS)
