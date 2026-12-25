"""Local verification. Never print credentials or raw provider responses."""
import argparse
import getpass
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


def models():
    from app.ingestion.embeddings import DIMENSION, EMBEDDING_VERSION, get_encoder
    from app.retrieval.dense import dense_vector
    from app.retrieval.sparse import sparse_vector

    enc = get_encoder()
    query = "Which day is team lunch?"
    dense = dense_vector(query, enc)
    sparse = sparse_vector(query, enc)
    assert len(dense) == DIMENSION and sparse and sparse.indices
    print("[PASS] Existing local embedding version:", EMBEDDING_VERSION)
    print("[PASS] Dense query dimension:", len(dense))
    print("[PASS] BM25 query nonzero terms:", len(sparse.indices))


def routes():
    from app.main import app

    operation = app.openapi()["paths"]["/api/v1/workspaces/{wid}/search"]["post"]
    assert operation.get("security")
    print("[PASS] POST /api/v1/workspaces/{wid}/search (bearer protected)")


def live(args):
    import httpx

    if args.workspace_id is None or not args.query:
        raise SystemExit("Specify --workspace-id and --query for live verification.")
    headers = {"Origin": "http://localhost:3000", "X-CSRF-Protection": "1"}
    email = input("Local WorkSphere email: ").strip()
    password = getpass.getpass("Local WorkSphere password (hidden): ")
    with httpx.Client(base_url="http://localhost:8000", timeout=120,
                      trust_env=False, follow_redirects=False) as client:
        login = client.post("/api/v1/auth/login",headers=headers,
                            json={"email":email,"password":password})
        del password
        if login.status_code != 200:
            raise SystemExit(f"[FAIL] Login HTTP {login.status_code}.")
        token=login.json()["access_token"]
        try:
            for mode in ("dense","sparse","hybrid") if args.mode=="all" else (args.mode,):
                r=client.post(f"/api/v1/workspaces/{args.workspace_id}/search",
                              headers={"Authorization":f"Bearer {token}"},
                              json={"query":args.query,"limit":args.limit,"mode":mode})
                if r.status_code != 200:
                    raise SystemExit(f"[FAIL] {mode} HTTP {r.status_code}")
                result=r.json()
                assert result["mode"]==mode and result["count"]==len(result["items"])
                assert len(result["items"])<=args.limit
                print(f"\n[PASS] {mode}: {result['count']} passages; {result['latency_ms']} ms; {result['score_kind']}")
                for i,row in enumerate(result["items"],1):
                    assert row["rank"]==i
                    print(f"  {i}. {row['filename']} | chunk {row['chunk_index']} | score {row['score']:.6f} | dense rank {row['dense_rank']} | sparse rank {row['sparse_rank']}")
                    if args.show_text:
                        print("    ",row["text"])
                        print("    locator:",row["source_locator"])
                if args.expect_filename:
                    assert any(row["filename"]==args.expect_filename for row in result["items"]), "Expected filename not retrieved"
                if args.expect_text:
                    assert any(args.expect_text.casefold() in row["text"].casefold() for row in result["items"]), "Expected evidence not retrieved"
            print("\n[SUCCESS] Live search verification passed. No LLM call made.")
        finally:
            try:
                response=client.post("/api/v1/auth/logout",headers=headers)
                if response.status_code!=204:
                    print("[NOTICE] Smoke-test session logout not confirmed.")
            except httpx.HTTPError:
                print("[NOTICE] Smoke-test session logout not confirmed.")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["models","routes","live"])
    parser.add_argument("--workspace-id",type=UUID)
    parser.add_argument("--query")
    parser.add_argument("--mode",choices=["all","dense","sparse","hybrid"],default="all")
    parser.add_argument("--limit",type=int,choices=range(1,21),default=5)
    parser.add_argument("--expect-filename")
    parser.add_argument("--expect-text")
    parser.add_argument("--show-text",action="store_true",help="Only use on synthetic/nonprivate files")
    args=parser.parse_args()
    try:
        {"models":models,"routes":routes,"live":lambda:live(args)}[args.action]()
    except Exception:
        sys.exit("[FAIL] Verification failed; private details suppressed.")
