"""Real synthetic workspace chat smoke. Never print credentials, tokens or raw errors."""

import argparse
import getpass
import json
import sys
from uuid import UUID, uuid4

import httpx

SAFE_CODES = {
    "LLM_DISABLED",
    "LLM_TIMEOUT",
    "LLM_NETWORK",
    "LLM_AUTH",
    "LLM_RATE_LIMIT",
    "LLM_UPSTREAM",
    "LLM_MODEL_UNAVAILABLE",
    "LLM_REJECTED",
    "LLM_BAD_RESPONSE",
    "RAG_UNAVAILABLE",
    "CHAT_UNAVAILABLE",
}


def request_turn(client, base, cid, token, question):
    answer, sources, done = [], [], False
    with client.stream(
        "POST",
        f"{base}/conversations/{cid}/messages/stream",
        headers={"Authorization": f"Bearer {token}", "Accept": "text/event-stream"},
        json={
            "mode": "knowledge",
            "content": question,
            "client_request_id": str(uuid4()),
        },
    ) as r:
        if r.status_code != 200:
            raise SystemExit(f"[FAIL] Grounded request HTTP {r.status_code}")
        event = None
        for line in r.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                if event == "delta":
                    answer.append(data["text"])
                elif event == "citations":
                    sources = data["sources"]
                elif event == "error":
                    code = data.get("code")
                    if not isinstance(code, str) or code not in SAFE_CODES:
                        code = "UNKNOWN_SAFE_ERROR"
                    raise SystemExit(f"[FAIL] Grounded backend error: {code}")
                elif event == "done":
                    done = data["status"] == "COMPLETED"
    if not done or not answer:
        raise SystemExit("[FAIL] No completed answer.")
    return "".join(answer), sources


def live(args):
    if (
        input("Confirm synthetic workspace and approved provider use (yes/no): ")
        .strip()
        .lower()
        != "yes"
    ):
        raise SystemExit("[SKIP] Live provider use not confirmed.")
    headers = {"Origin": "http://localhost:3000", "X-CSRF-Protection": "1"}
    email = input("Local WorkSphere email: ").strip()
    password = getpass.getpass("Local WorkSphere password (hidden): ")
    base = f"/api/v1/workspaces/{args.workspace_id}"
    with httpx.Client(
        base_url="http://localhost:8000",
        timeout=360,
        trust_env=False,
        follow_redirects=False,
    ) as c:
        r = c.post(
            "/api/v1/auth/login",
            headers=headers,
            json={"email": email, "password": password},
        )
        del password
        if r.status_code != 200:
            raise SystemExit(f"[FAIL] Login HTTP {r.status_code}")
        token = r.json()["access_token"]
        auth = {"Authorization": f"Bearer {token}"}
        try:
            r = c.post(
                base + "/conversations",
                headers=auth,
                json={"title": "Phase 9 synthetic RAG smoke"},
            )
            r.raise_for_status()
            cid = r.json()["id"]
            expected = []
            for question in (
                "Which day is team lunch?",
                "When are staff members scheduled to eat together?",
            ):
                answer, sources = request_turn(c, base, cid, token, question)
                if not (
                    "friday" in answer.casefold()
                    and sources
                    and all(
                        s["is_valid"] and f"[{s['source_label']}]" in answer
                        for s in sources
                    )
                ):
                    raise SystemExit(
                        "[FAIL] Answerable synthetic question lacks valid Friday evidence."
                    )
                print("[PASS] Answerable question:", question)
                print("Answer:", answer)
                for source in sources:
                    print(
                        f"  [{source['source_label']}] {source['filename']} | {source['source_locator']}"
                    )
                expected.append((answer, sources))
            for question in (
                "What is the exact yearly budget for a lunar base?",
                "What time does team lunch start?",
                "Who pays for team lunch?",
            ):
                absent, empty = request_turn(c, base, cid, token, question)
                if (
                    absent
                    != "I do not have enough evidence in this workspace to answer."
                    or empty
                ):
                    raise SystemExit(
                        "[FAIL] Unanswerable question did not abstain: " + question
                    )
                print("[PASS] Unanswerable question abstained:", question)
                expected.append((absent, []))
            history = c.get(
                f"{base}/conversations/{cid}/messages", headers=auth
            ).json()["items"]
            if len(history) != 2 * len(expected) or any(
                history[2 * i + 1]["content"] != answer
                or history[2 * i + 1]["citations"] != sources
                for i, (answer, sources) in enumerate(expected)
            ):
                raise SystemExit(
                    "[FAIL] Persisted answer or citations differ from the live result."
                )
            print("[PASS] All five answers and citations restored from PostgreSQL.")
            print(
                "[SUCCESS] Synthetic live RAG smoke complete. New conversation retained:",
                cid,
            )
        finally:
            try:
                if c.post("/api/v1/auth/logout", headers=headers).status_code != 204:
                    print("[NOTICE] Smoke session logout not confirmed.")
            except httpx.HTTPError:
                print("[NOTICE] Smoke session logout not confirmed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["live"])
    parser.add_argument("--workspace-id", required=True, type=UUID)
    args = parser.parse_args()
    try:
        live(args)
    except Exception:
        sys.exit("[FAIL] RAG verification failed; sensitive details suppressed.")
