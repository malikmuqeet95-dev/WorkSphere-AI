import json
from uuid import uuid4

import httpx
import pytest

from app.llm.config import LLMSettings
from app.llm.errors import LLMError
from app.llm.prompts import render
from app.llm.structured import generate_structured, validate_answer
from app.llm.types import GenerationResult, Usage


def result(raw, finish="stop"):
    return GenerationResult(
        request_id=uuid4(),
        provider="groq",
        model="openai/gpt-oss-120b",
        content=raw,
        finish_reason=finish,
        usage=Usage(),
        latency_ms=1,
    )


@pytest.mark.parametrize(
    "raw",
    [
        '{"answer":"", "source_labels":[]}',
        '{"answer":"  ", "source_labels":[]}',
        '{"answer":123,"source_labels":[]}',
        '{"answer":"ok","source_labels":["S2"]}',
        '{"answer":"ok","source_labels":["S1","S1"]}',
        '{"answer":"ok","source_labels":[1]}',
        '{"answer":"ok","source_labels":[],"extra":1}',
        '{"answer":"ok","answer":"duplicate","source_labels":[]}',
        "not-json",
        "[]",
        '{"answer":"ok"}',
    ],
)
def test_reject_invalid(raw):
    with pytest.raises(LLMError, match="LLM_BAD_RESPONSE"):
        validate_answer(result(raw), ("S1",))


def test_truncated():
    with pytest.raises(LLMError, match="LLM_BAD_RESPONSE"):
        validate_answer(result('{"answer":"ok","source_labels":[]}', "length"))


def test_valid():
    assert (
        validate_answer(
            result('{"answer":"ok","source_labels":["S1"]}'), ("S1",)
        ).answer
        == "ok"
    )


@pytest.mark.parametrize(
    "provider,model", [("groq", "openai/gpt-oss-120b"), ("ollama", "qwen2.5:1.5b")]
)
def test_native_schema(provider, model):
    settings = LLMSettings(
        llm_provider=provider,
        llm_model=model,
        llm_allow_cloud=True,
        groq_api_key="test-synthetic",
        _env_file=None,
    )

    def handler(request):
        body = json.loads(request.content)
        assert body["stream"] is False
        raw = '{"answer":"4","source_labels":[]}'
        if provider == "groq":
            schema = body["response_format"]["json_schema"]
            assert schema["strict"] is True
            assert schema["schema"]["additionalProperties"] is False
            return httpx.Response(
                200,
                json={
                    "model": model,
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": raw},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 2},
                },
            )
        assert body["format"]["required"] == ["answer", "source_labels"]
        return httpx.Response(
            200,
            json={
                "model": model,
                "message": {"role": "assistant", "content": raw},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 5,
                "eval_count": 2,
            },
        )

    generated = generate_structured(
        settings,
        render("general_chat", "2+2?").request,
        transport=httpx.MockTransport(handler),
    )
    assert generated.answer.answer == "4"
    assert generated.generation.usage.input_tokens == 5
