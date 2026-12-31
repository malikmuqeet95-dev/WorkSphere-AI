"""Backend-only, opt-in LLM settings. Never print the settings object."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import PROJECT_ROOT

GROQ_MODELS = frozenset({"openai/gpt-oss-20b", "openai/gpt-oss-120b"})
LOCAL_MODELS = frozenset({"qwen2.5:1.5b", "qwen2.5:7b", "llama3.2:3b"})
DEFAULT_MODELS = {"groq": "openai/gpt-oss-20b", "ollama": "qwen2.5:1.5b"}
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"


class LLMSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8-sig",
        extra="ignore",
        hide_input_in_errors=True,
        frozen=True,
    )

    llm_provider: Literal["disabled", "groq", "ollama"] = "disabled"
    llm_model: str = ""
    llm_allow_cloud: bool = False
    groq_api_key: SecretStr = Field(default=SecretStr(""), repr=False)
    llm_timeout_seconds: int = Field(default=60, ge=5, le=300)
    llm_max_output_tokens: int = Field(default=1024, ge=128, le=1024)
    llm_temperature: float = Field(default=0.1, ge=0, le=1)
    # Reserved for P08-S06. No automatic replay in this session.
    llm_max_retries: int = Field(default=2, ge=0, le=2)

    @model_validator(mode="after")
    def check_provider(self):
        if self.llm_provider == "disabled":
            return self
        model = self.selected_model
        if self.llm_provider == "groq":
            if not self.llm_allow_cloud:
                raise ValueError("Groq requires explicit cloud opt-in")
            key = self.groq_api_key.get_secret_value()
            if (
                not key
                or len(key) > 512
                or not key.isascii()
                or any(ord(c) <= 32 or ord(c) == 127 for c in key)
                or key.lower() in {"replace_me", "your_api_key", "placeholder"}
            ):
                raise ValueError("Configure a real Groq API key locally")
            if model not in GROQ_MODELS:
                raise ValueError("Unsupported Groq model")
        elif model not in LOCAL_MODELS:
            raise ValueError("Unsupported local Ollama model")
        return self

    @property
    def selected_model(self) -> str:
        if self.llm_provider == "disabled":
            return ""
        return self.llm_model.strip() or DEFAULT_MODELS[self.llm_provider]


@lru_cache(maxsize=1)
def get_llm_settings() -> LLMSettings:
    return LLMSettings()
