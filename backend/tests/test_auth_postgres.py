"""Run only with the Phase 4 disposable PostgreSQL database helper."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.auth_config import AuthSettings
from app.core.tokens import InvalidToken, decode_access, refresh_digest
from app.db.migration_support import project_engine, run_revision, temporary_database
from app.models.entities import AuditLog, RefreshToken, User
from app.schemas.auth import Login, ProfileUpdate, Register
from app.services import accounts, auth_sessions

pytestmark = pytest.mark.skipif(
    os.getenv("WORKSPHERE_RUN_DB_TESTS") != "1",
    reason="Explicit PostgreSQL test opt-in required",
)
PASSWORD = "synthetic-password-only-123"


@pytest.fixture(scope="module")
def test_engine():
    with temporary_database(project_engine()) as engine:
        run_revision(engine, "upgrade", "head")
        yield engine


@pytest.fixture
def db(test_engine):
    with test_engine.connect() as conn:
        outer = conn.begin()
        try:
            with Session(
                bind=conn, join_transaction_mode="create_savepoint"
            ) as session:
                yield session
        finally:
            outer.rollback()


@pytest.fixture
def settings():
    return AuthSettings(auth_jwt_secret=token_urlsafe(64), _env_file=None)


def account(db):
    user = accounts.register(
        db,
        Register(
            email=f"test-{uuid4().hex}@example.com",
            password=PASSWORD,
            full_name="Synthetic",
        ),
    )
    return user, Login(email=user.email, password=PASSWORD)


def test_register_duplicate_and_profile(db):
    user, credentials = account(db)
    with db.begin():
        row = db.get(User, user.id)
        assert row.password_hash.startswith("$argon2id$")
        assert (
            db.scalar(select(AuditLog).where(AuditLog.actor_user_id == user.id)).action
            == "USER_REGISTERED"
        )
    with pytest.raises(accounts.DuplicateEmail):
        accounts.register(
            db,
            Register(
                email=credentials.email.upper(),
                password=PASSWORD,
                full_name="Duplicate",
            ),
        )
    assert accounts.profile(db, user.id) == user
    assert (
        accounts.update_profile(
            db, user.id, ProfileUpdate(full_name="Updated")
        ).full_name
        == "Updated"
    )


def test_registration_atomic_rollback(db, monkeypatch):
    email = f"rollback-{uuid4().hex}@example.com"

    def fail(*args):
        raise RuntimeError("simulated")

    monkeypatch.setattr(accounts, "audit", fail)
    with pytest.raises(RuntimeError):
        accounts.register(
            db, Register(email=email, password=PASSWORD, full_name="Rollback")
        )
    with db.begin():
        assert db.scalar(select(User).where(User.email == email)) is None


def test_login_and_hashed_storage(db, settings):
    user, credentials = account(db)
    grant = auth_sessions.login(db, credentials, settings)
    assert decode_access(grant.access_token, settings) == user.id
    assert grant.refresh_token not in repr(grant)
    with db.begin():
        row = db.scalar(select(RefreshToken).where(RefreshToken.user_id == user.id))
        assert row.token_hash == refresh_digest(grant.refresh_token)
        assert row.token_hash != grant.refresh_token
        assert row.revoked_at is None


@pytest.mark.parametrize("case", ["wrong", "missing", "inactive"])
def test_invalid_credentials(db, settings, case):
    user, credentials = account(db)
    if case == "wrong":
        credentials = Login(email=user.email, password="wrong")
    elif case == "missing":
        credentials = Login(email="missing@example.com", password=PASSWORD)
    else:
        with db.begin():
            db.execute(update(User).where(User.id == user.id).values(is_active=False))
    with pytest.raises(accounts.InvalidCredentials, match="Invalid credentials"):
        auth_sessions.login(db, credentials, settings)


def test_rotation_and_replay_revokes_only_affected_family(db, settings):
    user, credentials = account(db)
    a = auth_sessions.login(db, credentials, settings)
    b = auth_sessions.login(db, credentials, settings)
    rotated = auth_sessions.refresh(db, a.refresh_token, settings)
    assert rotated.refresh_token != a.refresh_token
    assert rotated.refresh_expires_at == a.refresh_expires_at
    assert decode_access(rotated.access_token, settings) == user.id
    with db.begin():
        old = db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == refresh_digest(a.refresh_token)
            )
        )
        new = db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == refresh_digest(rotated.refresh_token)
            )
        )
        assert new.rotated_from_id == old.id and new.family_id == old.family_id
        assert old.revoked_at is not None
    with pytest.raises(InvalidToken):
        auth_sessions.refresh(db, a.refresh_token, settings)
    with db.begin():
        row = db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == refresh_digest(rotated.refresh_token)
            )
        )
        assert row.revoked_at is not None
    with pytest.raises(InvalidToken):
        auth_sessions.refresh(db, rotated.refresh_token, settings)
    assert (
        auth_sessions.refresh(db, b.refresh_token, settings).refresh_token
        != b.refresh_token
    )


def test_logout_idempotent(db, settings):
    user, credentials = account(db)
    grant = auth_sessions.login(db, credentials, settings)
    auth_sessions.logout(db, grant.refresh_token)
    auth_sessions.logout(db, grant.refresh_token)
    auth_sessions.logout(db, "invalid")
    with pytest.raises(InvalidToken):
        auth_sessions.refresh(db, grant.refresh_token, settings)
    # Existing JWTs are valid until expiration, per architecture.
    assert decode_access(grant.access_token, settings) == user.id


def test_expired_and_inactive_sessions(db, settings):
    user, credentials = account(db)
    grant = auth_sessions.login(db, credentials, settings)
    now = datetime.now(UTC)
    with db.begin():
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id)
            .values(
                created_at=now - timedelta(days=8), expires_at=now - timedelta(days=1)
            )
        )
    with pytest.raises(InvalidToken):
        auth_sessions.refresh(db, grant.refresh_token, settings)
    second = auth_sessions.login(db, credentials, settings)
    with db.begin():
        db.execute(update(User).where(User.id == user.id).values(is_active=False))
    with pytest.raises(InvalidToken):
        auth_sessions.refresh(db, second.refresh_token, settings)
    with pytest.raises(accounts.InvalidCredentials):
        accounts.profile(db, user.id)


def test_concurrent_rotation(test_engine, settings):
    # Separate real connections and committed records in disposable database.
    with Session(test_engine) as db:
        user, credentials = account(db)
        grant = auth_sessions.login(db, credentials, settings)

    def rotate():
        with Session(test_engine) as db:
            try:
                return auth_sessions.refresh(db, grant.refresh_token, settings)
            except InvalidToken:
                return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: rotate(), range(2)))
    winners = [result for result in results if result is not None]
    assert len(winners) == 1
    with Session(test_engine) as db, pytest.raises(InvalidToken):
        auth_sessions.refresh(db, winners[0].refresh_token, settings)
    with Session(test_engine) as db, db.begin():
        rows = db.scalars(
            select(RefreshToken).where(RefreshToken.user_id == user.id)
        ).all()
        assert len(rows) == 2 and all(row.revoked_at is not None for row in rows)
