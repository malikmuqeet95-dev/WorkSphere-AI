"""Synthetic live checks. No user files, DB rows, access tokens or provider keys."""
import argparse
import asyncio
import sys
from pathlib import Path
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.llm.config import get_llm_settings
from app.llm.errors import LLMError
from app.llm.prompts import render
from app.llm.streaming import Delta, Finished, stream_answer
from app.llm.structured import generate_structured


def structured():
    settings = get_llm_settings()
    request = render("general_chat", "What is 2 + 2? Return a short answer.").request
    result = generate_structured(settings, request)
    assert result.answer.source_labels == []
    print(f"[PASS] Structured output: {settings.llm_provider}/{settings.selected_model}")
    print("[PASS] Strict JSON schema and source-label validation")
    print("Answer to synthetic question:", result.answer.answer)
    print("Input tokens:", result.generation.usage.input_tokens)
    print("Output tokens:", result.generation.usage.output_tokens)


async def streamed():
    settings = get_llm_settings()
    request = render("general_chat", "Explain a vector database in two short sentences.").request
    chunks = []
    usage = None
    start = monotonic()
    async for event in stream_answer(settings, request):
        if isinstance(event, Delta):
            chunks.append(event.text)
            print(event.text, end="", flush=True)
        elif isinstance(event, Finished):
            usage = event.usage
    print()
    assert chunks and usage is not None and "".join(chunks).strip()
    print(f"[PASS] Real incremental provider stream: {settings.llm_provider}/{settings.selected_model}")
    print("Delta count:", len(chunks))
    print("Input tokens (None = not reported):", usage.input_tokens)
    print("Output tokens (None = not reported):", usage.output_tokens)
    print("Elapsed ms:", round((monotonic()-start)*1000))
    print("[PASS] Provider terminal marker received")
    print("Synthetic smoke only; no database writes.")


def routes():
    from app.main import app
    paths = app.openapi()["paths"]
    base = "/api/v1/workspaces/{wid}"
    expected = {
        "/conversations": ["post", "get"],
        "/conversations/{cid}": ["get", "patch", "delete"],
        "/conversations/{cid}/messages": ["get"],
        "/conversations/{cid}/messages/stream": ["post"],
        "/usage/summary": ["get"],
    }
    for suffix, methods in expected.items():
        for method in methods:
            operation = paths[base + suffix][method]
            assert operation.get("security"), f"No bearer security on {method} {suffix}"
            print(f"[PASS] {method.upper()} {base}{suffix}")
    assert "text/event-stream" in paths[base + "/conversations/{cid}/messages/stream"]["post"]["responses"]["200"]["content"]
    print("[SUCCESS] Eight protected operations, including SSE contract.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["structured", "stream", "routes"])
    args = parser.parse_args()
    try:
        {"structured": structured, "stream": lambda: asyncio.run(streamed()), "routes": routes}[args.action]()
    except LLMError as exc:
        sys.exit(f"[FAIL] {exc.code}")
    except Exception:
        sys.exit("[FAIL] Verification failed; sensitive details suppressed")
