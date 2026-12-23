"""Account registration and credential authentication; own fresh transactions."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.passwords import dummy_hash, hash_password, needs_rehash, verify_password
from app.models.entities import AuditLog, User
from app.schemas.auth import Login, ProfileUpdate, Register, UserProfile


class AuthError(Exception):
    pass


class DuplicateEmail(AuthError):
    pass


class InvalidCredentials(AuthError):
    pass


def audit(
    db: Session,
    uid: UUID,
    action: str,
    resource_type: str = "user",
    resource_id: UUID | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_user_id=uid,
            workspace_id=None,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id or uid,
            metadata_={},
        )
    )


def register(db: Session, data: Register) -> UserProfile:
    hashed = hash_password(data.password.get_secret_value())
    try:
        with db.begin():
            user = User(
                email=data.email, password_hash=hashed, full_name=data.full_name
            )
            db.add(user)
            db.flush()
            audit(db, user.id, "USER_REGISTERED")
            return UserProfile.model_validate(user)
    except IntegrityError as exc:
        if (
            getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            == "uq_users_email"
        ):
            raise DuplicateEmail("Email already registered") from None
        raise


def authenticate_locked(db: Session, data: Login) -> User:
    """Internal; caller owns transaction. User lock serializes session operations."""
    user = db.scalar(select(User).where(User.email == data.email).with_for_update())
    encoded = user.password_hash if user is not None else dummy_hash()
    matched = verify_password(data.password.get_secret_value(), encoded)
    if user is None or not matched or not user.is_active:
        raise InvalidCredentials("Invalid credentials")
    if needs_rehash(encoded):
        user.password_hash = hash_password(data.password.get_secret_value())
    return user


def profile(db: Session, uid: UUID) -> UserProfile:
    with db.begin():
        user = db.get(User, uid)
        if user is None or not user.is_active:
            raise InvalidCredentials("Invalid credentials")
        return UserProfile.model_validate(user)


def update_profile(db: Session, uid: UUID, data: ProfileUpdate) -> UserProfile:
    with db.begin():
        user = db.scalar(select(User).where(User.id == uid).with_for_update())
        if user is None or not user.is_active:
            raise InvalidCredentials("Invalid credentials")
        user.full_name = data.full_name
        audit(db, uid, "USER_PROFILE_UPDATED")
        db.flush()
        db.refresh(user)
        return UserProfile.model_validate(user)
