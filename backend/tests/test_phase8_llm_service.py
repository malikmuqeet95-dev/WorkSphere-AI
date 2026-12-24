import json

import httpx
import pytest

from app.llm.config import GROQ_URL, OLLAMA_URL, LLMSettings
from app.llm.errors import LLMError
from app.llm.service import LLMService, build_provider
from app.llm.types import GenerationRequest, Message


def settings(provider="groq"):
    return LLMSettings(
        _env_file=None,
        llm_provider=provider,
        llm_model="",
        llm_allow_cloud=provider == "groq",
        groq_api_key="synthetic-secret",
        llm_temperature=0.1,
        llm_timeout_seconds=60,
        llm_max_output_tokens=1024,
        llm_max_retries=2,
    )


def request():
    return GenerationRequest(
        messages=(
            Message(role="system", content="Be concise."),
            Message(role="user", content="Synthetic question."),
        )
    )


def hosted_response(**overrides):
    return {
        "model": "openai/gpt-oss-20b",
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "Synthetic answer.",
                    "reasoning": "private provider metadata",
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 20, "completion_tokens": 10},
    } | overrides


def run(handler, provider="groq"):
    adapter = build_provider(settings(provider), httpx.MockTransport(handler))
    return LLMService(adapter).generate(request())


def test_groq_contract_and_usage():
    def handler(req):
        assert str(req.url) == GROQ_URL
        assert req.headers["Authorization"] == "Bearer synthetic-secret"
        data = json.loads(req.content)
        assert data["stream"] is False
        assert data["include_reasoning"] is False
        assert data["max_completion_tokens"] == 1024
        assert data["reasoning_effort"] == "low"
        assert data["messages"][-1]["content"] == "Synthetic question."
        return httpx.Response(200, json=hosted_response())

    result = run(handler)
    assert result.content == "Synthetic answer."
    assert result.usage.input_tokens == 20
    assert result.usage.output_tokens == 10
    assert result.provider == "groq"
    assert result.finish_reason == "stop"
    assert "private provider metadata" not in result.model_dump_json()
    assert "Synthetic answer." not in repr(result)


def test_ollama_contract_no_secret_sent():
    def handler(req):
        assert str(req.url) == OLLAMA_URL
        assert "Authorization" not in req.headers
        data = json.loads(req.content)
        assert data["model"] == "qwen2.5:1.5b"
        assert data["stream"] is False
        assert data["options"]["num_ctx"] == 8192
        return httpx.Response(
            200,
            json={
                "model": data["model"],
                "done": True,
                "done_reason": "stop",
                "message": {"role": "assistant", "content": "Local answer"},
                "prompt_eval_count": 11,
                "eval_count": 3,
            },
        )

    result = run(handler, "ollama")
    assert result.provider == "ollama"
    assert result.usage.output_tokens == 3


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "LLM_AUTH"),
        (403, "LLM_AUTH"),
        (404, "LLM_MODEL_UNAVAILABLE"),
        (429, "LLM_RATE_LIMIT"),
        (503, "LLM_UPSTREAM"),
        (400, "LLM_REJECTED"),
        (302, "LLM_REJECTED"),
    ],
)
def test_http_errors_safe_and_no_replay(status, code):
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(
            status,
            text="synthetic-secret raw body",
            headers={"Location": "https://evil.test"},
        )

    with pytest.raises(LLMError, match=code) as exc:
        run(handler)
    assert len(calls) == 1
    assert "synthetic-secret" not in str(exc.value)


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (httpx.ReadTimeout, "LLM_TIMEOUT"),
        (httpx.ConnectError, "LLM_NETWORK"),
    ],
)
def test_transport_failures(error, code):
    def handler(req):
        raise error("synthetic-secret", request=req)

    with pytest.raises(LLMError, match=code):
        run(handler)


@pytest.mark.parametrize(
    "response",
    [
        hosted_response(model="unexpected-model"),
        hosted_response(choices=[]),
        hosted_response(
            choices=[
                {
                    "message": {"role": "assistant", "content": ""},
                    "finish_reason": "stop",
                }
            ]
        ),
        hosted_response(
            choices=[
                {
                    "message": {"role": "assistant", "content": "partial"},
                    "finish_reason": "tool_calls",
                }
            ]
        ),
        hosted_response(usage={"prompt_tokens": -1}),
        hosted_response(usage={"prompt_tokens": True}),
        hosted_response(usage={"prompt_tokens": "12"}),
    ],
)
def test_invalid_provider_payload(response):
    with pytest.raises(LLMError, match="LLM_BAD_RESPONSE"):
        run(lambda _: httpx.Response(200, json=response))


def test_response_size_limit():
    with pytest.raises(LLMError, match="LLM_BAD_RESPONSE"):
        run(lambda _: httpx.Response(200, content=b"x" * (513 * 1024)))


def test_non_json():
    with pytest.raises(LLMError, match="LLM_BAD_RESPONSE"):
        run(lambda _: httpx.Response(200, text="not JSON"))


def test_missing_usage_not_fabricated():
    result = run(lambda _: httpx.Response(200, json=hosted_response(usage=None)))
    assert result.usage.input_tokens is None
    assert result.usage.output_tokens is None


def test_length_finish_remains_explicit():
    item = hosted_response()
    item["choices"][0]["finish_reason"] = "length"
    assert run(lambda _: httpx.Response(200, json=item)).finish_reason == "length"


def test_disabled_makes_no_call():
    with pytest.raises(LLMError, match="LLM_DISABLED"):
        build_provider(settings("disabled"))
