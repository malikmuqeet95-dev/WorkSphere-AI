"""Browser-session and Redis configuration; never print secret values."""

from functools import lru_cache
from urllib.parse import urlsplit

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.auth_config import PROJECT_ROOT


class HttpAuthSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8-sig",
        extra="ignore",
        hide_input_in_errors=True,
    )
    auth_allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    auth_cookie_secure: bool = True
    auth_rate_redis_url: SecretStr | None = None
    redis_url: SecretStr | None = None
    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    redis_password: SecretStr | None = None
    redis_db: int = 0

    @property
    def origins(self) -> list[str]:
        return [value.strip() for value in self.auth_allowed_origins.split(",")]

    @model_validator(mode="after")
    def validate_origins(self):
        for origin in self.origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.path
                or parsed.query
                or parsed.fragment
                or "*" in origin
                or origin != f"{parsed.scheme}://{parsed.netloc}"
            ):
                raise ValueError(
                    "AUTH_ALLOWED_ORIGINS requires exact comma-separated origins"
                )
            if not self.auth_cookie_secure and parsed.hostname not in {
                "localhost",
                "127.0.0.1",
                "::1",
            }:
                raise ValueError("Insecure cookies are restricted to loopback origins")
            if (
                parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
                and parsed.scheme != "https"
            ):
                raise ValueError("Non-loopback origins require HTTPS")
        return self


@lru_cache(maxsize=1)
def get_http_auth_settings() -> HttpAuthSettings:
    return HttpAuthSettings()
