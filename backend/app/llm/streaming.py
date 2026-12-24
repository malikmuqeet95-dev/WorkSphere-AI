"""Bounded asynchronous provider streams. Never replay visible output."""

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from time import monotonic

import httpx

from app.llm.config import GROQ_URL, OLLAMA_URL, LLMSettings
from app.llm.errors import LLMError
from app.llm.providers import _status
from app.llm.types import MAX_ANSWER_CHARS, GenerationRequest, Usage

MAX_WIRE_BYTES = 1024 * 1024
MAX_FRAMES = 16384


@dataclass(frozen=True)
class Delta:
    text: str


@dataclass(frozen=True)
class Finished:
    usage: Usage


async def provider_frames(
    settings: LLMSettings, request: GenerationRequest, transport=None
):
    groq = settings.llm_provider == "groq"
    if settings.llm_provider == "disabled":
        raise LLMError("LLM_DISABLED")
    url = GROQ_URL if groq else OLLAMA_URL
    body = {
        "model": settings.selected_model,
        "messages": [m.model_dump() for m in request.messages],
        "stream": True,
    }
    headers = {"Accept-Encoding": "identity"}
    if groq:
        body.update(
            temperature=settings.llm_temperature,
            max_completion_tokens=settings.llm_max_output_tokens,
            reasoning_effort="low",
            include_reasoning=False,
        )
        headers["Authorization"] = "Bearer " + settings.groq_api_key.get_secret_value()
    else:
        body["options"] = {
            "temperature": settings.llm_temperature,
            "num_predict": settings.llm_max_output_tokens,
            "num_ctx": 8192,
        }
    try:
        async with (
            httpx.AsyncClient(
                timeout=httpx.Timeout(
                    settings.llm_timeout_seconds,
                    connect=min(10, settings.llm_timeout_seconds),
                ),
                trust_env=False,
                follow_redirects=False,
                transport=transport,
            ) as client,
            client.stream("POST", url, json=body, headers=headers) as response,
        ):
            _status(response.status_code)
            size = frames = chars = 0
            finish = None
            usage = Usage()
            # SSE data lines from Groq; newline-delimited JSON from Ollama.
            async for line in response.aiter_lines():
                size += len(line.encode("utf-8")) + 1
                if size > MAX_WIRE_BYTES:
                    raise ValueError
                if not line:
                    continue
                if groq:
                    if line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        raise ValueError
                    line = line[5:].lstrip()
                    if line == "[DONE]":
                        if finish != "stop" or not chars:
                            raise ValueError
                        yield Finished(usage)
                        return
                frames += 1
                if frames > MAX_FRAMES:
                    raise ValueError
                obj = json.loads(line)
                if (
                    not isinstance(obj, dict)
                    or obj.get("error")
                    or obj.get("model") != settings.selected_model
                ):
                    raise ValueError
                if groq:
                    statistics = obj.get("usage") or (obj.get("x_groq") or {}).get(
                        "usage"
                    )
                    if statistics is not None:
                        usage = Usage(
                            input_tokens=statistics.get("prompt_tokens"),
                            output_tokens=statistics.get("completion_tokens"),
                        )
                    choices = obj["choices"]
                    if not choices:
                        continue
                    (choice,) = choices
                    if finish is not None or choice.get("index", 0) != 0:
                        raise ValueError
                    msg = choice["delta"]
                    finish = choice.get("finish_reason")
                    if finish not in (None, "stop"):
                        raise ValueError
                else:
                    msg = obj["message"]
                    if obj.get("done") is True:
                        finish = obj.get("done_reason")
                        usage = Usage(
                            input_tokens=obj.get("prompt_eval_count"),
                            output_tokens=obj.get("eval_count"),
                        )
                        if finish != "stop":
                            raise ValueError
                    elif obj.get("done") is not False:
                        raise ValueError
                if (
                    msg.get("role") not in (None, "assistant")
                    or msg.get("tool_calls")
                    or msg.get("function_call")
                ):
                    raise ValueError
                part = msg.get("content")
                if part is not None:
                    if not isinstance(part, str) or "\x00" in part:
                        raise ValueError
                    chars += len(part)
                    if chars > MAX_ANSWER_CHARS:
                        raise ValueError
                    if part:
                        yield Delta(part)
                if not groq and finish == "stop":
                    if not chars:
                        raise ValueError
                    yield Finished(usage)
                    return
            raise ValueError  # EOF without terminal provider marker
    except LLMError:
        raise
    except httpx.TimeoutException:
        raise LLMError("LLM_TIMEOUT") from None
    except httpx.HTTPError:
        raise LLMError("LLM_NETWORK") from None
    except (ValueError, KeyError, AttributeError, TypeError, RecursionError):
        raise LLMError("LLM_BAD_RESPONSE") from None


async def stream_answer(
    settings: LLMSettings, request: GenerationRequest, transport=None
) -> AsyncIterator[Delta | Finished]:
    # One wall-clock budget includes attempts, reading and backoff.
    deadline = monotonic() + settings.llm_timeout_seconds
    emitted = False
    for attempt in range(settings.llm_max_retries + 1):
        source = provider_frames(settings, request, transport)
        try:
            while True:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise LLMError("LLM_TIMEOUT")
                try:
                    async with asyncio.timeout(remaining):
                        event = await anext(source)
                except TimeoutError:
                    raise LLMError("LLM_TIMEOUT") from None
                if isinstance(event, Delta):
                    emitted = True
                yield event
                if isinstance(event, Finished):
                    return
        except LLMError as exc:
            if (
                emitted
                or attempt >= settings.llm_max_retries
                or exc.code not in {"LLM_NETWORK", "LLM_UPSTREAM"}
            ):
                raise
            delay = 0.5 * (2**attempt)
            if monotonic() + delay >= deadline:
                raise LLMError("LLM_TIMEOUT") from None
        finally:
            await source.aclose()
        await asyncio.sleep(delay)
