"""Phase 7 configuration; reuse the existing private S3 credentials."""

from functools import lru_cache
from urllib.parse import quote, urlsplit, urlunsplit

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import PROJECT_ROOT
from app.core.http_auth_config import get_http_auth_settings

MAX_FILE = 20 * 1024 * 1024
MAX_ARTIFACT = 16 * 1024 * 1024
QUEUE = "worksphere.phase7.parse"
TASK = "worksphere.phase7.parse"


class StorageSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8-sig",
        extra="ignore",
        hide_input_in_errors=True,
    )
    s3_endpoint_url: str = "http://127.0.0.1:8333"
    s3_bucket: str = "worksphere-documents"
    s3_access_key: SecretStr
    s3_secret_key: SecretStr
    s3_region: str = "us-east-1"

    @field_validator(
        "s3_endpoint_url", "s3_bucket", "s3_access_key", "s3_secret_key", "s3_region"
    )
    @classmethod
    def nonempty(cls, value):
        raw = value.get_secret_value() if isinstance(value, SecretStr) else value
        if not raw.strip():
            raise ValueError("Storage setting cannot be empty")
        return value


@lru_cache
def storage_settings():
    return StorageSettings()


def broker_url():
    settings = get_http_auth_settings()
    if settings.redis_url:
        parts = urlsplit(settings.redis_url.get_secret_value())
        if (
            parts.scheme not in {"redis", "rediss"}
            or not parts.hostname
            or parts.query
            or parts.fragment
        ):
            raise ValueError("Unsupported Redis broker URL")
        return urlunsplit(parts._replace(path="/1"))
    if not settings.redis_password:
        raise ValueError("Redis broker password required")
    password = quote(settings.redis_password.get_secret_value(), safe="")
    return f"redis://:{password}@{settings.redis_host}:{settings.redis_port}/1"
