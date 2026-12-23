"""Transactional refresh rotation; raw tokens stay internal until HTTP integration."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.auth_config import AuthSettings
from app.core.tokens import (
    ACCESS_SECONDS,
    InvalidToken,
    issue_access,
    new_refresh,
    refresh_deadline,
    refresh_digest,
)
from app.models.entities import RefreshToken, User
from app.schemas.auth import Login
from app.services.accounts import audit, authenticate_locked


@dataclass(frozen=True)
class SessionGrant:
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    refresh_expires_at: datetime
    expires_in: int = ACCESS_SECONDS


def create_grant(db, uid, settings, now, family, deadline, previous=None):
    raw = new_refresh()
    row = RefreshToken(
        user_id=uid,
        token_hash=refresh_digest(raw),
        family_id=family,
        rotated_from_id=previous,
        expires_at=deadline,
        created_at=now,
    )
    db.add(row)
    db.flush()
    return SessionGrant(issue_access(uid, settings), raw, deadline)


def login(db: Session, data: Login, settings: AuthSettings) -> SessionGrant:
    with db.begin():
        user = authenticate_locked(db, data)
        now = datetime.now(UTC)
        family = uuid4()
        result = create_grant(db, user.id, settings, now, family, refresh_deadline(now))
        audit(db, user.id, "AUTH_LOGIN", "refresh_family", family)
        return result


def locked_token(db: Session, digest: str):
    uid = db.scalar(
        select(RefreshToken.user_id).where(RefreshToken.token_hash == digest)
    )
    if uid is None:
        return None, None
    # Always lock the user first, then re-read the token. At READ COMMITTED a
    # concurrent rotation is visible after we obtain the user lock.
    user = db.scalar(select(User).where(User.id == uid).with_for_update())
    token = db.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == digest)
        .execution_options(populate_existing=True)
    )
    return user, token


def revoke_family(db: Session, uid: UUID, family: UUID, now: datetime) -> None:
    db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.user_id == uid,
            RefreshToken.family_id == family,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )


def refresh(db: Session, raw: str, settings: AuthSettings) -> SessionGrant:
    digest = refresh_digest(raw)
    result = None
    with db.begin():
        user, token = locked_token(db, digest)
        now = datetime.now(UTC)
        if user is not None and token is not None and token.expires_at > now:
            if token.revoked_at is not None or not user.is_active:
                revoke_family(db, user.id, token.family_id, now)
                audit(
                    db,
                    user.id,
                    "AUTH_REFRESH_REUSE_OR_INACTIVE",
                    "refresh_family",
                    token.family_id,
                )
            else:
                token.revoked_at = now
                result = create_grant(
                    db,
                    user.id,
                    settings,
                    now,
                    token.family_id,
                    token.expires_at,
                    token.id,
                )
                audit(db, user.id, "AUTH_REFRESH", "refresh_family", token.family_id)
    # Crucial: reject AFTER transaction commits so replay revocation persists.
    if result is None:
        raise InvalidToken("Invalid refresh session")
    return result


def logout(db: Session, raw: str) -> None:
    try:
        digest = refresh_digest(raw)
    except InvalidToken:
        return
    with db.begin():
        user, token = locked_token(db, digest)
        if user is not None and token is not None:
            revoke_family(db, user.id, token.family_id, datetime.now(UTC))
            audit(db, user.id, "AUTH_LOGOUT", "refresh_family", token.family_id)
