import pytest
from pydantic import ValidationError

from app.llm.config import LLMSettings


def settings(**kwargs):
    # Explicit fake test configuration; do not read the project's secrets.
    values = {
        "llm_provider": "disabled",
        "llm_model": "",
        "llm_allow_cloud": False,
        "groq_api_key": "",
        "llm_timeout_seconds": 60,
        "llm_temperature": 0.1,
        "llm_max_output_tokens": 1024,
        "llm_max_retries": 2,
    }
    return LLMSettings(_env_file=None, **(values | kwargs))


def test_disabled_default():
    assert settings().selected_model == ""


def test_local_key_not_required():
    assert settings(llm_provider="ollama").selected_model == "qwen2.5:1.5b"


def test_explicit_cloud():
    s = settings(llm_provider="groq", llm_allow_cloud=True, groq_api_key="fake-key")
    assert s.selected_model == "openai/gpt-oss-20b"
    assert "fake-key" not in repr(s)


@pytest.mark.parametrize(
    "overrides",
    [
        {"llm_provider": "groq", "groq_api_key": "fake"},
        {"llm_provider": "groq", "llm_allow_cloud": True},
        {"llm_provider": "groq", "llm_allow_cloud": True, "groq_api_key": "replace_me"},
        {
            "llm_provider": "groq",
            "llm_allow_cloud": True,
            "groq_api_key": "bad\nheader",
        },
        {"llm_provider": "ollama", "llm_model": "qwen3:cloud"},
        {"llm_provider": "ollama", "llm_model": "https://outside.example"},
        {"llm_provider": "unknown"},
        {"llm_timeout_seconds": 0},
        {"llm_temperature": 2},
        {"llm_max_output_tokens": 9999},
        {"llm_max_retries": 9},
    ],
)
def test_invalid_configuration_fails_closed(overrides):
    with pytest.raises(ValidationError):
        settings(**overrides)
