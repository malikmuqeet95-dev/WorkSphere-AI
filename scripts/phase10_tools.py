"""Read-only Phase 10 CLI; no raw credentials, prompts, or provider errors."""
import argparse
import getpass
import hashlib
import json
import sys
from pathlib import Path
from uuid import UUID, uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import httpx

from app.agents.contracts import (
    ACTIVE_TIMEOUT_SECONDS, APPROVAL_EXPIRY_HOURS, MAX_GRAPH_STEPS, MAX_TOOL_CALLS,
    AgentError, AgentState, ToolScope,
)
from app.agents.registry import PROTECTED_TOOLS, tool_schemas
from app.agents.report import REPORT_PROMPT_VERSION, ReportResponseError, complete_report
from app.llm.errors import LLMError


def contracts():
    print("WORKSPHERE AI - PHASE 10 READ-ONLY TOOL CONTRACTS")
    for item in tool_schemas():
        digest = hashlib.sha256(json.dumps(item, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        print(f"[PASS] {item['id']} {item['name']} | read_only={item['read_only']}")
        print("  SHA-256:", digest)
    print("Protected and not executable:", ", ".join(sorted(PROTECTED_TOOLS)))
    print(f"Tool calls: {MAX_TOOL_CALLS}; graph steps: {MAX_GRAPH_STEPS}")
    print(f"Active budget: {ACTIVE_TIMEOUT_SECONDS}s; approval expiry: {APPROVAL_EXPIRY_HOURS}h")
    state = AgentState().transition("RUNNING").step(tool=True).transition("AWAITING_APPROVAL")
    state = state.transition("PENDING").transition("RUNNING").transition("COMPLETED")
    assert state.status == "COMPLETED" and state.tool_calls == 1
    print("[PASS] Declared transition contract; no approval execution yet.")
    print("[SUCCESS] Registry and state contract verified.")


def sources(items):
    for s in items:
        print(f"  [{s.source_label}] {s.filename} | {s.source_locator}")


def live(workspace_id):
    # Reuse the existing protected auth API, then execute tools against the same local DB.
    from app.agents.runner import ReadOnlyTools
    from app.db.session import get_session_factory
    from app.llm.config import get_llm_settings

    if input("Confirm an approved SYNTHETIC workspace and configured provider use (yes/no): ").strip().lower() != "yes":
        raise SystemExit("[SKIP] Live provider use not approved.")
    print("WORKSPHERE AI - PHASE 10 LIVE READ-ONLY SMOKE")
    settings = get_llm_settings()
    print("Provider:", settings.llm_provider, "/", settings.selected_model)
    headers = {"Origin": "http://localhost:3000", "X-CSRF-Protection": "1"}
    email = input("Local WorkSphere email: ").strip()
    password = getpass.getpass("Local WorkSphere password (hidden): ")
    with httpx.Client(base_url="http://localhost:8000", timeout=60, trust_env=False, follow_redirects=False) as client:
        response = client.post("/api/v1/auth/login", headers=headers, json={"email":email, "password":password})
        del password
        if response.status_code != 200:
            raise SystemExit(f"[FAIL] Local login HTTP {response.status_code}")
        try:
            me = client.get("/api/v1/auth/me", headers={"Authorization":"Bearer "+response.json()["access_token"]})
            if me.status_code != 200:
                raise SystemExit(f"[FAIL] Profile HTTP {me.status_code}")
            actor = UUID(me.json()["id"])
            # Model input cannot supply actor/workspace/consent. No new API routes.
            tools = ReadOnlyTools(get_session_factory(), ToolScope(actor, workspace_id, True), settings)
            hits = tools.invoke("search_knowledge", {"query":"team lunch", "mode":"hybrid", "limit":5})
            hit = next((h for h in hits.items if "friday" in h.text.casefold()), None)
            if hit is None:
                raise SystemExit("[FAIL] No Friday evidence found in synthetic workspace.")
            print("[PASS] Scoped hybrid search:", len(hits.items), "hits")
            print("  Matching file:", hit.filename)
            summary = tools.invoke("summarize_document", {"document_id":str(hit.document_id), "focus":"Which day is team lunch? Only summarize documented facts."})
            if summary.status != "COMPLETED" or "friday" not in summary.summary.casefold() or not summary.sources:
                raise SystemExit("[FAIL] Synthetic document summary lacks Friday or sources.")
            if any(s.document_id != hit.document_id for s in summary.sources):
                raise SystemExit("[FAIL] Summary cites a different document.")
            print("[PASS] Single-document cited summary")
            print("Summary:", summary.summary)
            print(f"Selected chunks: {summary.selected_chunks}/{summary.total_chunks}; full source coverage: {summary.complete_document}")
            sources(summary.sources)
            print("Usage:", summary.usage.input_tokens, summary.usage.output_tokens)
            print("[CHECK] Report prompt:", REPORT_PROMPT_VERSION)
            draft = tools.invoke("generate_report", {"title":"Team lunch policy", "objective":"Which day is team lunch? Report the documented schedule; do not infer additional facts."})
            if draft.status != "COMPLETED" or not draft.sources or "friday" not in draft.executive_summary.text.casefold():
                raise SystemExit("[FAIL] Report lacks Friday or valid sources.")
            print("[PASS] Structured business report draft")
            print("Title:", draft.title)
            print("Executive summary:", draft.executive_summary.text)
            for s in draft.findings:
                print("Finding:", s.text)
            for s in draft.recommendations:
                print("Proposed recommendation:", s.text)
            sources(draft.sources)
            print("Usage:", draft.usage.input_tokens, draft.usage.output_tokens)
            state = tools.complete()
            print(f"[PASS] Bounded run: {state.status}, {state.tool_calls} calls, {state.graph_steps} steps")
            print("[SUCCESS] Live synthetic read-only tools verified; no workflow or internal request persisted.")
        finally:
            try:
                if client.post("/api/v1/auth/logout",headers=headers).status_code != 204:
                    print("[NOTICE] Smoke logout not confirmed.")
            except httpx.HTTPError:
                print("[NOTICE] Smoke logout not confirmed.")


def probe():
    """One explicitly approved synthetic inference; no workspace/DB access."""
    from app.llm.config import get_llm_settings
    from app.retrieval.context import build_context
    from app.retrieval.rerank import Reranked
    from app.schemas.phase9 import Passage

    approved = input("Allow one configured-provider call with synthetic text only (yes/no): ")
    if approved.strip().lower() != "yes":
        raise SystemExit("[SKIP] Synthetic provider probe not approved.")
    settings = get_llm_settings()
    print("WORKSPHERE AI - SYNTHETIC REPORT PROVIDER PROBE")
    print("Provider:", settings.llm_provider, "/", settings.selected_model)
    print("Prompt:", REPORT_PROMPT_VERSION)
    passage = Passage(
        chunk_id=uuid4(), document_id=uuid4(), filename="synthetic-probe.txt",
        chunk_index=0, index_generation=1, source_locator={},
        text="The team lunch is on Friday.", rank=1, score=0.03,
    )
    grounding = build_context(
        "Which day is the team lunch?", [Reranked(passage, 8.0)]
    )
    result = complete_report(settings, "Team lunch policy", grounding)
    if (
        result.status != "COMPLETED"
        or "friday" not in result.executive_summary.text.casefold()
        or not result.sources
        or any(s.document_id != passage.document_id for s in result.sources)
    ):
        raise SystemExit("[FAIL] Synthetic report did not produce the documented fact.")
    print("[PASS] Structured report schema and citations verified.")
    print("Executive summary:", result.executive_summary.text)
    print("Usage:", result.usage.input_tokens, result.usage.output_tokens)
    print("[SUCCESS] Synthetic provider report probe passed; no database accessed.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["contracts", "live", "report-probe"])
    parser.add_argument("--workspace-id", type=UUID)
    args = parser.parse_args()
    if args.action == "contracts":
        contracts()
    elif args.action == "report-probe":
        probe()
    else:
        if args.workspace_id is None:
            parser.error("--workspace-id required for live")
        live(args.workspace_id)


if __name__ == "__main__":
    try:
        main()
    except ReportResponseError as exc:
        print("[DIAG] Report response stage:", exc.diagnostic)
        sys.exit("[FAIL] Provider error: " + exc.code)
    except LLMError as exc:
        sys.exit("[FAIL] Provider error: " + exc.code)
    except AgentError as exc:
        # AgentError is restricted to stable local codes.
        code = str(exc)
        sys.exit("[FAIL] " + (code if code.startswith("AGENT_") else "AGENT_ERROR"))
    except Exception:
        sys.exit("[FAIL] Verification failed; sensitive details suppressed.")
