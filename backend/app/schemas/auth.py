"""Public profile and bounded auth commands. Never serialize password inputs."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from email_validator import EmailNotValidError, validate_email
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    SecretStr,
    StringConstraints,
    field_validator,
)


def valid_name(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Invalid full name")
    return value


Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=150),
    AfterValidator(valid_name),
]
Email = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=320)
]


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    email: Email
    password: SecretStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        try:
            normalized = validate_email(
                value, check_deliverability=False, allow_smtputf8=False
            ).normalized.lower()
        except EmailNotValidError:
            raise ValueError("Invalid email address") from None
        if len(normalized) > 320:
            raise ValueError("Invalid email address")
        return normalized

    @field_validator("password")
    @classmethod
    def bound_password(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        try:
            length_bytes = len(raw.encode("utf-8"))
        except UnicodeError:
            raise ValueError("Invalid password") from None
        if not 1 <= len(raw) <= 128 or length_bytes > 512:
            raise ValueError("Invalid password length")
        return value


class Register(Credentials):
    full_name: Name

    @field_validator("password")
    @classmethod
    def minimum_password(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 12:
            raise ValueError("Password must contain at least 12 characters")
        return value


class Login(Credentials):
    pass


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: Name


class UserProfile(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    full_name: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
