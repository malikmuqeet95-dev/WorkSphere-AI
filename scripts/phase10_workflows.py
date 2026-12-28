"""Phase 10 local API verification. Only approved synthetic workspaces."""
import argparse
import getpass
import sys
from importlib.metadata import version
from pathlib import Path
from uuid import UUID, uuid4

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


def routes():
    from app.main import app

    expected = [
        ("post", "/api/v1/workspaces/{wid}/agent-runs"),
        ("get", "/api/v1/workspaces/{wid}/agent-runs"),
        ("get", "/api/v1/workspaces/{wid}/agent-runs/{rid}"),
        ("post", "/api/v1/workspaces/{wid}/agent-runs/{rid}/approvals/{aid}/decision"),
        ("get", "/api/v1/workspaces/{wid}/requests"),
        ("get", "/api/v1/workspaces/{wid}/requests/{qid}"),
    ]
    print("WORKSPHERE AI - PHASE 10 WORKFLOW CONTRACTS")
    print("LangGraph:", version("langgraph"))
    paths = app.openapi()["paths"]
    for method, path in expected:
        operation = paths[path][method]
        assert operation.get("security"), "Missing bearer contract"
        print("[PASS]", method.upper(), path, "(bearer protected)")
    print("[SUCCESS] Six workflow/request operations verified.")


def live(wid):
    print("WORKSPHERE AI - PHASE 10 LIVE WORKFLOW VERIFICATION")
    print("This will persist synthetic workflow history and ONE actual synthetic internal request.")
    if input("Approve synthetic workspace/provider use and persistence (yes/no): ").strip().lower() != "yes":
        raise SystemExit("[SKIP] No live requests made.")
    auth_headers = {"Origin": "http://localhost:3000", "X-CSRF-Protection": "1"}
    email = input("Local WorkSphere email: ").strip()
    password = getpass.getpass("Local WorkSphere password (hidden): ")
    base = f"/api/v1/workspaces/{wid}"
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=180, trust_env=False, follow_redirects=False) as c:
        res = c.post("/api/v1/auth/login", headers=auth_headers, json={"email": email, "password": password})
        del password
        if res.status_code != 200:
            raise SystemExit(f"[FAIL] Login HTTP {res.status_code}")
        bearer = {"Authorization": "Bearer " + res.json()["access_token"]}
        def get(path):
            res = c.get(base + path, headers=bearer)
            if res.status_code != 200:
                raise SystemExit(f"[FAIL] GET HTTP {res.status_code}")
            return res.json()
        def post(path, data, expected=202):
            res = c.post(base + path, headers=bearer, json=data)
            if res.status_code != expected:
                raise SystemExit(f"[FAIL] POST HTTP {res.status_code}; response suppressed")
            return res.json()
        def start(intent, expected="COMPLETED", key=None):
            data = {"workflow_type": "knowledge_assistant", "input": intent, "idempotency_key": key or str(uuid4())}
            receipt = post("/agent-runs", data)
            detail = get("/agent-runs/" + receipt["run_id"])
            if detail["status"] != expected:
                raise SystemExit("[FAIL] Run status: " + detail["status"] + " | " + str(detail.get("error_code")))
            return detail, data
        def dec(detail, choice):
            approval = detail["approval"]
            return post(f"/agent-runs/{detail['id']}/approvals/{approval['id']}/decision",
                {"decision": choice, "action_sha256": approval["action_sha256"]})
        try:
            search, _ = start({"operation": "search_knowledge", "instruction": "team lunch"})
            hits = search["output"]["result"]["items"]
            hit = next((h for h in hits if "friday" in h["text"].lower()), None)
            if not hit:
                raise SystemExit("[FAIL] Synthetic Friday evidence not found")
            print("[PASS] Actual LangGraph hybrid search:", len(hits), "hits")
            summary, _ = start({"operation": "summarize_document", "instruction": "Which day is team lunch?", "document_id": hit["document_id"], "allow_cloud": True})
            s = summary["output"]["result"]
            assert s["status"] == "COMPLETED" and "friday" in s["summary"].lower() and s["sources"]
            print("[PASS] Actual cited summary:", s["summary"])
            report, _ = start({"operation": "generate_report", "instruction": "Which day is team lunch? Report documented facts only.", "title": "Team lunch policy", "allow_cloud": True})
            r = report["output"]["result"]
            assert r["status"] == "COMPLETED" and "friday" in r["executive_summary"]["text"].lower() and r["sources"]
            print("[PASS] Actual structured report:", r["executive_summary"]["text"])
            print("Report sources:", ", ".join(x["filename"] for x in r["sources"]))
            auto, _ = start({"operation": "auto", "instruction": "Find the team lunch policy passages.", "allow_cloud": True})
            assert auto["output"]["tool"] in {"search_knowledge", "generate_report"}
            print("[PASS] Real LLM-selected read tool:", auto["output"]["tool"])
            baseline = get("/requests?limit=1&offset=0")["total"]
            title = "Phase 10 synthetic request " + uuid4().hex[:10]
            draft, sent = start({"operation": "prepare_internal_request", "instruction": "Prepare synthetic request", "request": {"title": title, "description": "Synthetic verification: review the documented Friday team lunch schedule."}}, "AWAITING_APPROVAL")
            assert get("/requests?limit=1&offset=0")["total"] == baseline
            replay = post("/agent-runs", sent)
            assert replay["run_id"] == draft["id"] and replay["status"] == "AWAITING_APPROVAL"
            print("[PASS] Draft only: no request created; idempotent start")
            action = draft["approval"]["action"]
            print("Exact action awaiting approval:", action["draft"]["title"])
            print("Description:", action["draft"]["description"])
            print("SHA-256:", draft["approval"]["action_sha256"])
            if input("Approve and persist exactly this synthetic request (yes/no): ").strip().lower() != "yes":
                raise SystemExit("[STOP] Awaiting approval; no request created.")
            a = dec(draft, "APPROVE")
            assert a["status"] == "APPROVED" and a["run_status"] == "COMPLETED"
            b = dec(draft, "APPROVE")
            assert a == b
            record = get("/requests/" + a["request_id"])
            assert record["title"] == title and record["status"] == "OPEN"
            assert get("/requests?limit=1&offset=0")["total"] == baseline + 1
            print("[PASS] Approved action persisted exactly once:", record["id"])
            restored = get("/agent-runs/" + draft["id"])
            assert restored["approval"]["consumed_at"] and restored["status"] == "COMPLETED"
            print("[PASS] Persisted execution and audit:")
            for item in restored["audit"]:
                print(" ", item["action"])
            reject, _ = start({"operation": "prepare_internal_request", "instruction": "Prepare rejection check", "request": {"title": "Phase 10 rejected synthetic request", "description": "This draft must never create a request."}}, "AWAITING_APPROVAL")
            assert dec(reject, "REJECT")["run_status"] == "REJECTED"
            assert get("/requests?limit=1&offset=0")["total"] == baseline + 1
            print("[PASS] Rejected action created no request")
            usage = c.get(base + "/usage/summary", headers=bearer)
            if usage.status_code == 200:
                print("[PASS] Persisted usage summary:", usage.json())
            else:
                print("[NOTICE] Usage summary requires workspace admin; HTTP", usage.status_code)
            print("[SUCCESS] Actual Phase 10 protected agent workflow verified.")
        finally:
            try:
                c.post("/api/v1/auth/logout", headers=auth_headers)
            except httpx.HTTPError:
                pass


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["routes", "live"])
    p.add_argument("--workspace-id", type=UUID)
    args = p.parse_args()
    if args.action == "routes":
        routes()
    elif args.workspace_id is None:
        p.error("--workspace-id required")
    else:
        live(args.workspace_id)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("[FAIL] Verification failed; sensitive input and provider detail suppressed.")
