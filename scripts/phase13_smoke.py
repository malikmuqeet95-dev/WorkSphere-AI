"""Readiness and explicitly approved synthetic HTTPS end-to-end smoke."""
import argparse
import json
import time
from uuid import uuid4

from phase13_env import routing

TEXT = "Synthetic deployment policy: Team lunch takes place on Friday."


class SmokeFailure(Exception):
    pass


def require(condition, label):
    if not condition:
        raise SmokeFailure(label)
    print("[PASS]", label, flush=True)


def response(client, method, path, status, **kwargs):
    result = client.request(method, path, **kwargs)
    require(result.status_code == status, f"{method} {path.split('/')[1]} returned {status}")
    return result


def identity(client, origin):
    creds = {"email": f"phase13-{uuid4().hex}@example.com", "password": f"Test-{uuid4().hex}!"}
    guard = {"Origin": origin, "X-CSRF-Protection": "1"}
    response(client, "POST", "/api/v1/auth/register", 201,
             json={**creds, "full_name": "Synthetic deployment account"}, headers=guard)
    login = response(client, "POST", "/api/v1/auth/login", 200, json=creds, headers=guard)
    cookie = login.headers.get("set-cookie", "").lower()
    require("httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie,
            "Refresh cookie flags")
    require("refresh_token" not in login.json(), "No refresh secret in JSON")
    token = login.json()["access_token"]
    if origin.startswith("https://"):
        refresh = response(client, "POST", "/api/v1/auth/refresh", 200, headers=guard)
        token = refresh.json()["access_token"]
    client.headers["Authorization"] = "Bearer " + token
    response(client, "GET", "/api/v1/auth/me", 200)
    return guard


def stream_answer(client, base, question):
    conv = response(client, "POST", base + "/conversations", 201,
                    json={"title": "Phase 13 deployment smoke"}).json()["id"]
    events = []
    with client.stream("POST", base + "/conversations/" + conv + "/messages/stream",
                       json={"content": question, "client_request_id": str(uuid4()),
                             "mode": "knowledge"}) as result:
        require(result.status_code == 200 and "text/event-stream" in result.headers.get("content-type", ""),
                "Authenticated SSE through gateway")
        event = ""
        data = []
        total = 0
        for line in result.iter_lines():
            total += len(line)
            if total > 100_000:
                raise SmokeFailure("Unexpected SSE size")
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif not line and data:
                events.append((event, json.loads("\n".join(data))))
                event, data = "", []
    require(bool(events) and events[-1] == ("done", {"status": "COMPLETED"})
            and all(e != "error" for e, _ in events), "SSE completed without error")
    answer = "".join(d["text"] for e, d in events if e == "delta")
    sources = [source for e, d in events if e == "citations" for source in d["sources"]]
    return answer, sources


def synthetic(client, outsider, origin, live):
    identity(client, origin)
    identity(outsider, origin)
    workspace = response(client, "POST", "/api/v1/workspaces", 201,
                         json={"name": "Phase13 synthetic " + uuid4().hex[:8]}).json()["id"]
    base = "/api/v1/workspaces/" + workspace
    document = response(client, "POST", base + "/documents", 202,
                        files={"file": ("phase13-policy.txt", TEXT.encode(), "text/plain")}).json()["document_id"]
    end = time.monotonic() + 240
    while time.monotonic() < end:
        status = client.get(base + "/documents/" + document)
        if status.status_code != 200 or status.json()["status"] == "FAILED":
            raise SmokeFailure("Ingestion failed")
        if status.json()["status"] == "READY":
            break
        time.sleep(4)
    else:
        raise SmokeFailure("Ingestion readiness timeout")
    require(True, "Real worker ingestion READY")
    result = response(client, "GET", base + "/documents/" + document + "/download", 200)
    require(result.content == TEXT.encode(), "Exact original-file download")
    query = {"query": "Which day is team lunch?", "mode": "hybrid", "limit": 5}
    matches = response(client, "POST", base + "/search", 200, json=query).json()["items"]
    require(any(row["document_id"] == document for row in matches), "Hybrid retrieval found uploaded policy")
    for path in ("", "/documents", "/documents/" + document, "/conversations", "/agent-runs", "/requests"):
        response(outsider, "GET", base + path, 404)
    response(outsider, "GET", base + "/documents/" + document + "/download", 404)
    response(outsider, "POST", base + "/search", 404, json=query)
    print("[PASS] Outsider denied all tested nested resources")
    if live:
        answer, sources = stream_answer(client, base, "Which day is team lunch?")
        require("friday" in answer.lower() and bool(sources)
                and all(s.get("is_valid") and s.get("document_id") == document for s in sources),
                "Live provider cited Friday from this uploaded document")
        print("[ANSWER]", answer)
        print("[SOURCES]", ", ".join(s["source_label"] + " " + s["filename"] for s in sources))
        answer, sources = stream_answer(client, base, "What is the company's annual revenue?")
        require("enough evidence" in answer.lower() and not sources, "Unsupported question abstains without citation")
    else:
        print("[NOT RUN] Live provider inference: use --live-llm with explicit synthetic consent")
    print("[PASS] Synthetic records remain in this isolated deployment for browser inspection")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--live-llm", action="store_true")
    args = parser.parse_args()
    mode = "stage" if args.origin == "http://localhost:8080" else "production"
    routing(mode, args.origin)
    if args.live_llm and not args.synthetic:
        raise ValueError("--live-llm requires --synthetic")
    if args.synthetic:
        if input("Create two synthetic accounts and a synthetic workspace on this deployment? (yes/no): ") != "yes":
            raise ValueError("Consent not given")
        if args.live_llm and input("Send only this synthetic policy/questions to configured LLM? (yes/no): ") != "yes":
            raise ValueError("Cloud consent not given")
    import httpx

    with httpx.Client(base_url=args.origin, timeout=150, follow_redirects=False, trust_env=False) as client, httpx.Client(
        base_url=args.origin, timeout=150, follow_redirects=False, trust_env=False
    ) as outsider:
        require(client.get("/").status_code == 200, "Frontend reachable")
        for path, expected in (("/api/v1/health", "ok"), ("/api/v1/ready", "ready")):
            result = client.get(path)
            require(result.status_code == 200 and result.json().get("status") == expected, path)
        response(client, "GET", "/api/v1/workspaces", 401)
        response(client, "POST", "/api/v1/auth/refresh", 403,
                 headers={"Origin": "https://not-authorized.example", "X-CSRF-Protection": "1"})
        if mode == "production":
            http_origin = args.origin.replace("https://", "http://", 1)
            redir = client.get(http_origin + "/")
            require(redir.status_code in {301, 308} and redir.headers.get("location") == args.origin + "/",
                    "Valid public TLS and HTTP-to-HTTPS redirect")
        else:
            print("[STAGE] Loopback HTTP only; public TLS not verified")
        if args.synthetic:
            synthetic(client, outsider, args.origin, args.live_llm)
    print("[SUCCESS] Requested smoke checks passed; inspect manual workflow and backup gates")


if __name__ == "__main__":
    try:
        main()
    except SmokeFailure as exc:
        raise SystemExit("[FAIL] " + str(exc)) from None
    except Exception:
        raise SystemExit("[FAIL] Smoke could not complete; check private service status and provider configuration") from None
