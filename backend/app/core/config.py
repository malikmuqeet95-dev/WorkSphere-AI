from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_VERSION = "1.3.0"
PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    # Application settings
    app_name: str = "WorkSphere AI"
    app_env: str = "development"
    app_version: str = APP_VERSION
    app_host: str = "127.0.0.1"
    app_port: int = Field(default=8000, ge=1, le=65535)
    debug: bool = False

    @field_validator("app_version")
    @classmethod
    def resolve_legacy_version(cls, value: str) -> str:
        return APP_VERSION if value == "0.1.0-dev" else value

    # API settings
    api_v1_prefix: str = "/api/v1"
    frontend_url: str = "http://localhost:3000"

    # Database settings
    database_url: SecretStr | None = None

    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)
    db_pool_timeout: int = Field(default=30, ge=1)
    db_pool_recycle: int = Field(default=1800, ge=1)
    db_connect_timeout: int = Field(default=5, ge=1)

    # Logging settings
    log_level: str = "INFO"

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
