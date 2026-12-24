"""HTTP adapters; no SDK coupling, arbitrary URL, redirect or automatic fallback."""

import json
from collections.abc import Callable
from typing import Any, Protocol
from uuid import uuid4

import httpx

from app.llm.config import GROQ_URL, OLLAMA_URL, LLMSettings
from app.llm.errors import LLMError
from app.llm.types import GenerationRequest, GenerationResult, Usage

MAX_RESPONSE_BYTES = 512 * 1024


class LLMProvider(Protocol):
    def complete(
        self, request: GenerationRequest, *, schema=None
    ) -> GenerationResult: ...


def _status(code: int) -> None:
    if 200 <= code < 300:
        return
    if code in (401, 403):
        raise LLMError("LLM_AUTH")
    if code == 429:
        raise LLMError("LLM_RATE_LIMIT")
    if code == 404:
        raise LLMError("LLM_MODEL_UNAVAILABLE")
    if code >= 500:
        raise LLMError("LLM_UPSTREAM")
    raise LLMError("LLM_REJECTED")


def _request_json(url, payload, headers, timeout, transport):
    try:
        with (
            httpx.Client(
                timeout=httpx.Timeout(timeout, connect=min(timeout, 10)),
                follow_redirects=False,
                trust_env=False,
                transport=transport,
            ) as client,
            client.stream(
                "POST",
                url,
                json=payload,
                headers={"Accept-Encoding": "identity", **headers},
            ) as response,
        ):
            _status(response.status_code)
            raw = bytearray()
            for block in response.iter_bytes(chunk_size=65536):
                raw.extend(block)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise LLMError("LLM_BAD_RESPONSE")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError
            return data
    except LLMError:
        raise
    except httpx.TimeoutException:
        raise LLMError("LLM_TIMEOUT") from None
    except httpx.HTTPError:
        raise LLMError("LLM_NETWORK") from None
    except (ValueError, TypeError, RecursionError):
        raise LLMError("LLM_BAD_RESPONSE") from None


def _normalize(
    data: dict,
    provider,
    model: str,
    latency_ms: int,
    extract: Callable[[dict], tuple[Any, Any, Any, Any]],
):
    try:
        # Reject a mismatched response identity and never persist hidden reasoning.
        if data.get("model") != model:
            raise ValueError
        text, finish, input_tokens, output_tokens = extract(data)
        if not isinstance(text, str) or not text.strip() or "\x00" in text:
            raise ValueError
        return GenerationResult(
            request_id=uuid4(),
            provider=provider,
            model=model,
            content=text,
            finish_reason=finish,
            latency_ms=latency_ms,
            usage=Usage(input_tokens=input_tokens, output_tokens=output_tokens),
        )
    except (ValueError, TypeError, IndexError, KeyError, AttributeError):
        raise LLMError("LLM_BAD_RESPONSE") from None


class GroqProvider:
    def __init__(self, settings: LLMSettings, transport=None):
        if settings.llm_provider != "groq" or not settings.llm_allow_cloud:
            raise LLMError("LLM_DISABLED")
        self.settings, self.transport = settings, transport

    def complete(self, request: GenerationRequest, *, schema=None) -> GenerationResult:
        from time import perf_counter

        s = self.settings
        model = s.selected_model
        started = perf_counter()
        data = _request_json(
            GROQ_URL,
            {
                "model": model,
                "messages": [m.model_dump() for m in request.messages],
                "stream": False,
                "temperature": s.llm_temperature,
                "max_completion_tokens": s.llm_max_output_tokens,
                "reasoning_effort": "low",
                "include_reasoning": False,
                **(
                    {
                        "response_format": {
                            "type": "json_schema",
                            "json_schema": {
                                "name": "worksphere_answer",
                                "strict": True,
                                "schema": schema,
                            },
                        }
                    }
                    if schema is not None
                    else {}
                ),
            },
            {"Authorization": "Bearer " + s.groq_api_key.get_secret_value()},
            s.llm_timeout_seconds,
            self.transport,
        )

        def extract(obj):
            (choice,) = obj["choices"]
            message = choice["message"]
            if message["role"] != "assistant" or message.get("tool_calls"):
                raise ValueError
            usage = obj.get("usage") or {}
            return (
                message["content"],
                choice["finish_reason"],
                usage.get("prompt_tokens"),
                usage.get("completion_tokens"),
            )

        return _normalize(
            data, "groq", model, round((perf_counter() - started) * 1000), extract
        )


class OllamaProvider:
    def __init__(self, settings: LLMSettings, transport=None):
        if settings.llm_provider != "ollama":
            raise LLMError("LLM_DISABLED")
        self.settings, self.transport = settings, transport

    def complete(self, request: GenerationRequest, *, schema=None) -> GenerationResult:
        from time import perf_counter

        s = self.settings
        model = s.selected_model
        started = perf_counter()
        data = _request_json(
            OLLAMA_URL,
            {
                "model": model,
                "messages": [m.model_dump() for m in request.messages],
                "stream": False,
                **({"format": schema} if schema is not None else {}),
                "options": {
                    "temperature": s.llm_temperature,
                    "num_predict": s.llm_max_output_tokens,
                    "num_ctx": 8192,
                },
            },
            {},
            s.llm_timeout_seconds,
            self.transport,
        )

        def extract(obj):
            message = obj["message"]
            if obj.get("done") is not True or message["role"] != "assistant":
                raise ValueError
            if message.get("tool_calls"):
                raise ValueError
            return (
                message["content"],
                obj.get("done_reason"),
                obj.get("prompt_eval_count"),
                obj.get("eval_count"),
            )

        return _normalize(
            data, "ollama", model, round((perf_counter() - started) * 1000), extract
        )
