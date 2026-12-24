import json

import httpx
import pytest

from app.llm.config import LLMSettings
from app.llm.errors import LLMError
from app.llm.prompts import render
from app.llm.streaming import Delta, Finished, stream_answer

MODEL = "openai/gpt-oss-120b"


def settings(**kwargs):
    return LLMSettings(
        llm_provider="groq",
        llm_model=MODEL,
        llm_allow_cloud=True,
        groq_api_key="synthetic-test",
        _env_file=None,
        **kwargs,
    )


def frame(content="", finish=None, **extra):
    return (
        "data: "
        + json.dumps(
            {
                "model": MODEL,
                "choices": [{"delta": {"content": content}, "finish_reason": finish}],
                **extra,
            }
        )
        + "\n\n"
    )


GOOD = (
    frame("Hello ")
    + frame("world")
    + frame(
        finish="stop", x_groq={"usage": {"prompt_tokens": 7, "completion_tokens": 3}}
    )
    + "data: [DONE]\n\n"
)


async def collect(s, transport):
    return [
        event
        async for event in stream_answer(
            s, render("general_chat", "Hello").request, transport
        )
    ]


async def test_groq_stream():
    def serve(request):
        assert request.url.host == "api.groq.com"
        body = json.loads(request.content)
        assert body["stream"] is True and body["include_reasoning"] is False
        return httpx.Response(200, text=GOOD)

    result = await collect(settings(), httpx.MockTransport(serve))
    assert result[:2] == [Delta("Hello "), Delta("world")]
    assert isinstance(result[-1], Finished)
    assert result[-1].usage.output_tokens == 3


@pytest.mark.parametrize(
    "wire",
    [
        frame("unfinished"),
        frame("truncated", "length") + "data: [DONE]\n\n",
        "data: broken\n\n",
        frame(finish="stop") + "data: [DONE]\n\n",
        frame("hello", "stop").replace(MODEL, "wrong") + "data: [DONE]\n\n",
        frame("a\x00b", "stop") + "data: [DONE]\n\n",
        frame("a" * 16001, "stop") + "data: [DONE]\n\n",
    ],
)
async def test_invalid(wire):
    with pytest.raises(LLMError, match="LLM_BAD_RESPONSE"):
        await collect(
            settings(), httpx.MockTransport(lambda _: httpx.Response(200, text=wire))
        )


async def test_retry_before_output():
    attempts = []

    def serve(_):
        attempts.append(1)
        return (
            httpx.Response(503)
            if len(attempts) == 1
            else httpx.Response(200, text=GOOD)
        )

    assert isinstance(
        (await collect(settings(), httpx.MockTransport(serve)))[-1], Finished
    )
    assert len(attempts) == 2


@pytest.mark.parametrize(
    "status,code", [(401, "LLM_AUTH"), (429, "LLM_RATE_LIMIT"), (400, "LLM_REJECTED")]
)
async def test_permanent_no_retry(status, code):
    attempts = []

    def serve(_):
        attempts.append(1)
        return httpx.Response(status)

    with pytest.raises(LLMError, match=code):
        await collect(settings(), httpx.MockTransport(serve))
    assert len(attempts) == 1


async def test_no_replay_after_delta():
    calls = []

    class Broken(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield frame("partial").encode()
            raise httpx.ReadError("secret details")

    def serve(_):
        calls.append(1)
        return httpx.Response(200, stream=Broken())

    with pytest.raises(LLMError, match="LLM_NETWORK"):
        await collect(settings(), httpx.MockTransport(serve))
    assert len(calls) == 1


async def test_ollama_stream():
    model = "qwen2.5:1.5b"
    wire = "\n".join(
        json.dumps(d)
        for d in [
            {
                "model": model,
                "message": {"role": "assistant", "content": "Hi"},
                "done": False,
            },
            {
                "model": model,
                "message": {"role": "assistant", "content": ""},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 4,
                "eval_count": 2,
            },
        ]
    )
    s = LLMSettings(llm_provider="ollama", llm_model=model, _env_file=None)
    result = await collect(
        s, httpx.MockTransport(lambda _: httpx.Response(200, text=wire))
    )
    assert result[0] == Delta("Hi")
    assert result[1].usage.input_tokens == 4


async def test_timeout_no_retry():
    def serve(_):
        raise httpx.ReadTimeout("private details")

    with pytest.raises(LLMError, match="LLM_TIMEOUT"):
        await collect(settings(), httpx.MockTransport(serve))


async def test_wall_clock_budget(monkeypatch):
    from app.llm import streaming

    ticks = iter([0.0, 301.0])
    monkeypatch.setattr(streaming, "monotonic", lambda: next(ticks))
    with pytest.raises(LLMError, match="LLM_TIMEOUT"):
        await collect(
            settings(),
            httpx.MockTransport(lambda _: pytest.fail("No network call allowed")),
        )


async def test_bad_usage_rejected():
    wire = frame("hi", "stop", usage={"prompt_tokens": -1}) + "data: [DONE]\n\n"
    with pytest.raises(LLMError, match="LLM_BAD_RESPONSE"):
        await collect(
            settings(), httpx.MockTransport(lambda _: httpx.Response(200, text=wire))
        )
