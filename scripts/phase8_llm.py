"""Run safe configuration, template or synthetic real-provider smoke checks."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.llm.config import get_llm_settings
from app.llm.errors import LLMError
from app.llm.prompts import PROMPTS, Evidence, render
from app.llm.service import get_llm_service


def config():
    settings = get_llm_settings()
    print(f"[PASS] Provider: {settings.llm_provider}")
    print(f"Model: {settings.selected_model or '-'}")
    print(f"Cloud opt-in: {settings.llm_allow_cloud}")
    print(f"Network timeout: {settings.llm_timeout_seconds}s")
    print(f"Output token cap: {settings.llm_max_output_tokens}")
    print("Credentials: not printed")
    return settings


def prompts():
    for spec in PROMPTS.values():
        print(f"[PASS] {spec.id}:v{spec.version} SHA256={spec.fingerprint}")
    example = render("grounded_answer", "How many days?", evidence=(
        Evidence(text="Synthetic policy: twenty annual leave days."),))
    assert example.request.messages[0].role == "system"
    assert '"label":"S1"' in example.request.messages[-1].content
    print("[PASS] Grounded fixture labels and message-role separation verified")
    print("No model request made.")


def smoke():
    settings = config()
    if settings.llm_provider == "disabled":
        raise LLMError("LLM_DISABLED")
    rendered = render("general_chat", "What is 2 + 2? Answer in one short sentence.")
    result = get_llm_service().generate(rendered.request)
    if result.finish_reason != "stop":
        raise LLMError("LLM_BAD_RESPONSE")
    print(f"[PASS] Live generation: {result.provider}/{result.model}")
    print(f"Response to synthetic question: {result.content}")
    print(f"Finish reason: {result.finish_reason}")
    print(f"Input tokens: {result.usage.input_tokens}")
    print(f"Output tokens: {result.usage.output_tokens}")
    print(f"Latency: {result.latency_ms} ms")
    print(f"Request ID: {result.request_id}")
    print(f"Prompt: {rendered.spec.id}:v{rendered.spec.version}")
    print("[PASS] Provider-independent result verified (no DB write)")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["config", "prompts", "smoke"])
    args = parser.parse_args()
    try:
        {"config": config, "prompts": prompts, "smoke": smoke}[args.action]()
    except LLMError as exc:
        sys.exit(f"[FAIL] {exc.code}")
    except Exception:
        sys.exit("[FAIL] Invalid configuration or verification failure (details suppressed)")


if __name__ == "__main__":
    main()
