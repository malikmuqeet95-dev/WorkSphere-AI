import argparse
import getpass
import json
import sys
from pathlib import Path
from uuid import UUID, uuid4

import httpx

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "backend"),
)

from app.retrieval.rerank import rerank, MIN_SCORE
from app.retrieval.context import build_context, labels
from app.schemas.phase9 import SearchResponse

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

DIRECT = "Which day is team lunch?"
SEMANTIC = "When are staff members scheduled to eat together?"


def inspect_search(client, base, auth, question, mode):
    print("\n" + "-" * 60)
    print("Query:", question)
    print("Mode:", mode)

    response = client.post(
        base + "/search",
        headers=auth,
        json={
            "query": question,
            "limit": 20,
            "mode": mode,
        },
    )

    print("HTTP status:", response.status_code)

    if response.status_code != 200:
        print("[FAIL] Retrieval request failed.")
        return None

    found = SearchResponse.model_validate(response.json())

    print("Retrieved passages:", found.count)
    print("Retrieval latency:", found.latency_ms, "ms")

    for passage in found.items:
        print(
            "  Rank:", passage.rank,
            "| Chunk:", passage.chunk_index,
            "| Retrieval score:", round(passage.score, 6),
            "| Contains Friday:", "friday" in passage.text.casefold(),
        )

    if mode == "sparse":
        if found.items:
            print("[PASS] Sparse retrieval returned passages.")
        else:
            print("[FAIL] Sparse retrieval returned no passages.")

        return found

    ranked = rerank(question, found.items)

    print("\nCROSS-ENCODER RESULTS")
    print("Relevance threshold:", MIN_SCORE)

    for hit in ranked:
        print(
            "  Score:", round(hit.score, 6),
            "| Accepted:", hit.score >= MIN_SCORE,
            "| Contains Friday:",
            "friday" in hit.passage.text.casefold(),
        )

    grounding = build_context(question, ranked)

    print("\nCONTEXT CONSTRUCTION")
    print("Selected sources:", len(grounding.sources))
    print("Allowed labels:", labels(grounding))
    print("Provider request prepared:", grounding.request is not None)

    if grounding.request is not None:
        print(
            "Prompt characters:",
            sum(
                len(message.content)
                for message in grounding.request.messages
            ),
        )
    else:
        print("[NOTICE] Local insufficient-evidence decision.")

    return found


def inspect_generation(client, base, auth):
    response = client.post(
        base + "/conversations",
        headers=auth,
        json={"title": "Phase 9 live diagnostic"},
    )

    if response.status_code != 201:
        print("[FAIL] Conversation creation HTTP:", response.status_code)
        return

    cid = response.json()["id"]

    answer = []
    sources = []
    completed = False

    print("\n" + "-" * 60)
    print("LIVE GROUNDED GENERATION")

    with client.stream(
        "POST",
        f"{base}/conversations/{cid}/messages/stream",
        headers={
            **auth,
            "Accept": "text/event-stream",
        },
        json={
            "mode": "knowledge",
            "content": DIRECT,
            "client_request_id": str(uuid4()),
        },
    ) as stream:

        print("HTTP status:", stream.status_code)

        if stream.status_code != 200:
            print("[FAIL] Stream request failed.")
            return

        event = None

        for line in stream.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
                print("SSE event:", event)

            elif line.startswith("data: "):
                data = json.loads(line[6:])

                if event == "error":
                    code = data.get("code")

                    if code not in SAFE_CODES:
                        code = "UNKNOWN_SAFE_ERROR"

                    print("[FAIL] BACKEND ERROR CODE:", code)
                    return

                if event == "delta":
                    answer.append(data["text"])

                elif event == "citations":
                    sources = data["sources"]

                elif event == "done":
                    completed = data.get("status") == "COMPLETED"

    print("Stream completed:", completed)
    print("Answer contains Friday:", "friday" in "".join(answer).casefold())
    print("Citations returned:", len(sources))
    print(
        "All citations valid:",
        bool(sources) and all(s.get("is_valid") for s in sources),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace-id", required=True, type=UUID)
    args = parser.parse_args()

    print("=" * 60)
    print("WORKSPHERE AI - PHASE 9 LIVE DIAGNOSTIC")
    print("=" * 60)

    email = input("Local WorkSphere email: ").strip()
    password = getpass.getpass("Local WorkSphere password (hidden): ")

    origin = {
        "Origin": "http://localhost:3000",
        "X-CSRF-Protection": "1",
    }

    base = f"/api/v1/workspaces/{args.workspace_id}"

    with httpx.Client(
        base_url="http://localhost:8000",
        timeout=360,
        trust_env=False,
        follow_redirects=False,
    ) as client:

        login = client.post(
            "/api/v1/auth/login",
            headers=origin,
            json={"email": email, "password": password},
        )

        del password

        if login.status_code != 200:
            raise SystemExit(f"[FAIL] Login HTTP {login.status_code}")

        auth = {
            "Authorization": "Bearer " + login.json()["access_token"]
        }

        try:
            inspect_search(client, base, auth, "Friday", "sparse")
            inspect_search(client, base, auth, "team lunch", "sparse")
            direct = inspect_search(client, base, auth, DIRECT, "hybrid")
            inspect_search(client, base, auth, SEMANTIC, "hybrid")

            print("\nThe next check may call your configured LLM provider.")
            print("Use only a workspace containing approved synthetic files.")

            confirm = input(
                "Confirm approved synthetic workspace and provider use (yes/no): "
            ).strip().lower()

            if confirm == "yes" and direct is not None and direct.count:
                inspect_generation(client, base, auth)
            else:
                print("[SKIP] Live generation not performed.")

        finally:
            try:
                client.post("/api/v1/auth/logout", headers=origin)
            except httpx.HTTPError:
                print("[NOTICE] Diagnostic logout not confirmed.")

    print("\nDiagnostic finished. No raw prompts or credentials printed.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("[FAIL] Diagnostic exception type:", type(exc).__name__)
        sys.exit(1)
