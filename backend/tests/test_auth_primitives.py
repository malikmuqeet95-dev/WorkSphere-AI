from datetime import UTC, datetime
from secrets import token_urlsafe
from uuid import uuid4

import jwt
import pytest
from pydantic import ValidationError

from app.core.auth_config import AuthSettings
from app.core.passwords import hash_password, needs_rehash, verify_password
from app.core.tokens import (
    ACCESS_SECONDS,
    ALGORITHM,
    AUDIENCE,
    ISSUER,
    InvalidToken,
    decode_access,
    issue_access,
    new_refresh,
    refresh_digest,
)
from app.schemas.auth import Login, ProfileUpdate, Register, UserProfile


@pytest.fixture
def settings():
    return AuthSettings(auth_jwt_secret=token_urlsafe(64), _env_file=None)


def test_argon2id_salted_and_verified():
    password = "sample password 123"
    encoded = hash_password(password)
    assert encoded.startswith("$argon2id$")
    assert encoded != hash_password(password)
    assert verify_password(password, encoded)
    assert not verify_password("wrong", encoded)
    assert not needs_rehash(encoded)


@pytest.mark.parametrize("encoded", ["hello", "$argon2id$invalid"])
def test_malformed_hash(encoded):
    assert not verify_password("test", encoded)


def test_register_normalizes_without_trimming_password():
    payload = Register(
        email="  ALICE@EXAMPLE.COM ", password="  valid password  ", full_name=" Alice "
    )
    assert payload.email == "alice@example.com"
    assert payload.full_name == "Alice"
    assert payload.password.get_secret_value() == "  valid password  "
    assert "valid password" not in repr(payload)


@pytest.mark.parametrize(
    "overrides",
    [
        {"email": "not-email"},
        {"password": "short"},
        {"password": "x" * 129},
        {"full_name": " "},
        {"is_active": False},
        {"role": "ADMIN"},
    ],
)
def test_register_validation(overrides):
    data = dict(
        email="alice@example.com", password="long example password", full_name="Alice"
    )
    data.update(overrides)
    with pytest.raises(ValidationError):
        Register(**data)


def test_login_bound_and_profile_update():
    with pytest.raises(ValidationError):
        Login(email="alice@example.com", password="x" * 129)
    with pytest.raises(ValidationError):
        ProfileUpdate(full_name="Alice", email="new@example.com")
    assert "password_hash" not in UserProfile.model_fields


def test_random_key_required():
    with pytest.raises(ValidationError):
        AuthSettings(auth_jwt_secret="short", _env_file=None)


def test_jwt_roundtrip(settings):
    uid = uuid4()
    token = issue_access(uid, settings)
    assert decode_access(token, settings) == uid
    data = jwt.decode(token, options={"verify_signature": False})
    assert data["exp"] - data["iat"] == ACCESS_SECONDS
    assert "role" not in data


@pytest.mark.parametrize(
    "overrides",
    [
        {"iss": "bad"},
        {"aud": "bad"},
        {"token_use": "refresh"},
        {"sub": "bad"},
        {"jti": "bad"},
        {"exp": 1},
        {"nbf": 9999999999},
        {"iat": "123"},
        {"aud": [AUDIENCE, "other"]},
    ],
)
def test_invalid_claims(settings, overrides):
    now = int(datetime.now(UTC).timestamp())
    payload = dict(
        sub=str(uuid4()),
        jti=str(uuid4()),
        iss=ISSUER,
        aud=AUDIENCE,
        token_use="access",
        iat=now,
        nbf=now,
        exp=now + ACCESS_SECONDS,
    )
    payload.update(overrides)
    token = jwt.encode(
        payload, settings.auth_jwt_secret.get_secret_value(), algorithm=ALGORITHM
    )
    with pytest.raises(InvalidToken):
        decode_access(token, settings)


def test_jwt_expired_missing_and_wrong_key(settings):
    now = int(datetime.now(UTC).timestamp()) - 1000
    data = dict(
        sub=str(uuid4()),
        jti=str(uuid4()),
        iss=ISSUER,
        aud=AUDIENCE,
        token_use="access",
        iat=now,
        nbf=now,
        exp=now + ACCESS_SECONDS,
    )
    key = settings.auth_jwt_secret.get_secret_value()
    expired = jwt.encode(data, key, algorithm=ALGORITHM)
    del data["exp"]
    missing = jwt.encode(data, key, algorithm=ALGORITHM)
    wrong = issue_access(
        uuid4(), AuthSettings(auth_jwt_secret=token_urlsafe(64), _env_file=None)
    )
    none_alg = jwt.encode(data, key="", algorithm="none")
    for token in (expired, missing, wrong, none_alg, "garbage"):
        with pytest.raises(InvalidToken):
            decode_access(token, settings)


def test_refresh_digest_and_entropy():
    first, second = new_refresh(), new_refresh()
    assert first != second and len(first) == 64
    assert len(refresh_digest(first)) == 64
    assert refresh_digest(first) == refresh_digest(first)
    assert refresh_digest(first) != first
    with pytest.raises(InvalidToken):
        refresh_digest("not-a-refresh-token")
