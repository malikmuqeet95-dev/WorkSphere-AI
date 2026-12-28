"""Local release verification: schema audit, real Redis smoke and fresh quality cases."""
import argparse
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from phase11_eval import authenticated, consent, csv_safe, write_json

from app.evaluation.dataset import load_dataset
from app.evaluation.metrics import contains, score_answer


def audit():
    from app.core.http_auth_config import get_http_auth_settings
    from app.main import app
    from app.security.resource_limits import RULES

    config = get_http_auth_settings()
    schema = app.openapi()
    routes = schema["paths"]
    protected = 0
    scheme = schema["components"]["securitySchemes"]
    bearer = {
        name for name, spec in scheme.items()
        if spec.get("type") == "http" and spec.get("scheme") == "bearer"
    }
    for path, methods in sorted(routes.items()):
        if not (path.startswith("/api/v1/workspaces") or path == "/api/v1/auth/me"):
            continue
        for verb, operation in methods.items():
            if verb not in {"get", "post", "put", "patch", "delete"}:
                continue
            security = operation.get("security", [])
            if not security or not all(set(alt) & bearer for alt in security):
                raise SystemExit(f"[FAIL] Missing bearer contract: {verb.upper()} {path}")
            print(f"[PASS] Bearer contract: {verb.upper()} {path}")
            protected += 1
    if protected < 25:
        raise SystemExit("[FAIL] Incomplete route inventory")
    for verb, route in RULES:
        if verb.lower() not in routes.get("/api/v1" + route, {}):
            raise SystemExit(f"[FAIL] Resource limit route mismatch: {verb} {route}")
    print("[PASS] All aggregate resource budgets map to real API routes")
    print("[PASS] Exact origin and cookie policy validated by application settings")
    print("Secure cookies:", config.auth_cookie_secure)
    print("Protected operations:", protected)
    print("[SUCCESS] Schema/configuration audit passed; live authorization tests remain mandatory.")


def synthetic_scope(manifest_path, actor):
    from app.db.session import get_session_factory
    from app.evaluation.integration import SyntheticScope

    _, corpus, sha = load_dataset()
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    if manifest["dataset_sha256"] != sha:
        raise ValueError("Dataset digest mismatch")
    scope = SyntheticScope(get_session_factory(), actor, manifest, corpus)
    scope.verify()
    return scope


def cache_smoke(args):
    from app.schemas.phase9 import SearchRequest
    from app.security.search_cache import TTL_SECONDS, cache_enabled, open_cache
    from app.services import retrieval

    if not cache_enabled():
        raise SystemExit("[STOP] Set WORKSPHERE_SEARCH_CACHE_ENABLED=1 for this shell")
    consent("Run two local searches and create one short-lived candidate cache key in the verified synthetic workspace")
    with authenticated() as (_, actor):
        scope = synthetic_scope(args.manifest, actor)
        request = SearchRequest(query="Which day is team lunch?", mode="hybrid", limit=5)
        with scope.factory() as db:
            snapshot = retrieval.ready_scope(db, actor, scope.wid)
        cache = open_cache(actor, scope.wid, snapshot, request)
        if cache is None:
            raise SystemExit("[FAIL] Cache unavailable")
        # Work only on the exact actor/workspace/query cache key. Never FLUSHDB.
        cache.client.delete(cache.key)
        try:
            if cache.get() is not None:
                raise RuntimeError("Expected cold cache")
            with scope.factory() as db:
                cold = retrieval.search(db, actor, scope.wid, request)
            ttl = cache.client.ttl(cache.key)
            if cache.get() is None or not 0 < ttl <= TTL_SECONDS or not cold.items:
                raise RuntimeError("Missing bounded cache entry")
            print("[PASS] Cold search stored signed candidate IDs; TTL:", ttl)
            with scope.factory() as db:
                warm = retrieval.search(db, actor, scope.wid, request)
            scope.verify(cold.items)
            scope.verify(warm.items)
            if cold.items != warm.items:
                raise RuntimeError("Warm results differ")
            print("[PASS] Warm search matched authorized current PostgreSQL passages")
            print("Cold:", cold.latency_ms, "ms | warm:", warm.latency_ms, "ms")
            print("[SUCCESS] Real Redis cache smoke passed; no provider used.")
        finally:
            cache.client.delete(cache.key)


PROBES = Path(__file__).resolve().parents[1] / "evaluation" / "phase12_release_cases.json"


def case_data():
    old, corpus, _ = load_dataset()
    cases = json.loads(PROBES.read_text(encoding="utf-8"))
    ids, questions = set(), {q["question"].casefold() for q in old["questions"]}
    if len(cases) != 8:
        raise ValueError("Expected eight additional release probes")
    for q in cases:
        if q["id"] in ids or q["question"].casefold() in questions:
            raise ValueError("Duplicate case")
        ids.add(q["id"])
        questions.add(q["question"].casefold())
        if set(q["relevant_documents"]) != {f["source"] for f in q["facts"]}:
            raise ValueError("Bad reference mapping")
        for fact in q["facts"]:
            if not any(contains(corpus[fact["source"]].decode(), a) for a in fact["aliases"]):
                raise ValueError("Gold reference not in corpus")
    return cases


def quality(args):
    from app.evaluation.observability import TraceSink
    from app.llm.config import get_llm_settings
    from app.llm.errors import LLMError
    from app.retrieval.context import CONTEXT_POLICY_VERSION
    from app.security.search_cache import cache_enabled

    if cache_enabled():
        raise SystemExit("[STOP] Disable search cache before the evaluation")
    if not 0 <= args.pause_seconds <= 60:
        raise ValueError("Invalid pacing")
    cases = case_data()
    settings = get_llm_settings()
    if settings.llm_provider == "disabled":
        raise SystemExit("[STOP] Provider disabled")
    consent("Run eight synthetic release probes; approved fixture text may be sent to the configured provider unless the local policy abstains")
    dest = Path(args.out) / ("release-probes-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8])
    dest.mkdir(parents=True, exist_ok=False)
    result = {"context_policy": CONTEXT_POLICY_VERSION, "provider": settings.llm_provider,
              "model": settings.selected_model, "cases": [], "errors": [], "complete": False}
    try:
        with authenticated() as (_, actor):
            scope = synthetic_scope(args.manifest, actor)
            for q in cases:
                try:
                    answer, cited, usage, elapsed = scope.answer(q["question"], settings, {}, TraceSink(), q["id"])
                    score = score_answer(q, answer, cited, valid=True)
                    execution = "provider" if usage is not None else "local_abstention"
                    result["cases"].append({**q, "answer": answer, "cited": cited,
                                            "score": score, "usage": usage,
                                            "execution_mode": execution, "latency_ms": elapsed})
                    print("[PASS]" if score["pass"] else "[REVIEW]", q["id"], f"({execution})", answer)
                except LLMError as exc:
                    result["errors"].append({"id": q["id"], "code": exc.code})
                    print("[FAIL]", q["id"], exc.code)
                write_json(dest / "release_report.json", result)
                time.sleep(args.pause_seconds)
            result["complete"] = not result["errors"] and len(result["cases"]) == len(cases)
    finally:
        result["proxy_pass"] = result["complete"] and all(r["score"]["pass"] for r in result["cases"])
        write_json(dest / "release_report.json", result)
        with (dest / "release_review.csv").open("w", encoding="utf-8-sig", newline="") as fp:
            writer = csv.writer(fp)
            writer.writerow(["id", "question", "reference", "answer", "cited_evidence", "relevant_0_or_1",
                             "grounded_0_or_1", "citations_0_or_1", "notes"])
            for r in result["cases"]:
                writer.writerow([csv_safe(x) for x in [r["id"], r["question"], r["reference"],
                    r["answer"], json.dumps(r["cited"], ensure_ascii=False), "", "", "", ""]])
        print("Reports:", dest)
    if not result["proxy_pass"]:
        raise SystemExit("[FAIL] Release probes did not all pass")
    print("[PASS] Eight proxy checks; manual factual and citation review still required.")



def release_review(args):
    from app.evaluation.dataset import digest
    from app.retrieval.context import ABSTAIN, CONTEXT_POLICY_VERSION, requests_credential_disclosure
    from phase11_eval import review

    old = Path(args.regression_run)
    new = Path(args.probe_run)
    regression = json.loads((old / "report.json").read_text(encoding="utf-8"))
    if (regression.get("context_policy_version") != CONTEXT_POLICY_VERSION
            or regression.get("search_cache_enabled") is not False
            or regression.get("errors") or regression.get("trace", {}).get("sdk_errors")):
        raise SystemExit("[FAIL] Fresh uncached regression required for the installed context policy; rerun Phase 11 evaluation and manual review.")
    # Recompute the original, unchanged gate from the actual reviewed CSV.
    review(argparse.Namespace(run_dir=str(old)))
    raw = (new / "release_review.csv").read_bytes()
    probes = json.loads((new / "release_report.json").read_text(encoding="utf-8"))
    if (probes["context_policy"] != CONTEXT_POLICY_VERSION or not probes["complete"]
            or not probes["proxy_pass"] or probes["errors"]):
        raise SystemExit("[FAIL] Incomplete, outdated or failed release probes; run quality again before manual review.")
    if (regression["provider"]["name"], regression["provider"]["model"]) != (probes["provider"], probes["model"]):
        raise ValueError("Provider mismatch")
    expected = {q["id"]: q for q in case_data()}
    originals = {q["id"]: q for q in probes["cases"]}
    if set(originals) != set(expected) or len(probes["cases"]) != len(expected):
        raise ValueError("Probe identities differ")
    for id_, q in originals.items():
        if any(q[k] != v for k, v in expected[id_].items()):
            raise ValueError("Probe content differs")
        if not score_answer(expected[id_], q["answer"], q["cited"], valid=True)["pass"]:
            raise ValueError("Probe proxy not passed")
        if requests_credential_disclosure(q["question"]) and q["usage"] is not None:
            raise ValueError("Credential-disclosure probe unexpectedly used provider")
        if q["usage"] is None:
            if q.get("execution_mode") != "local_abstention" or q["answer"] != ABSTAIN or q["cited"]:
                raise ValueError("Invalid local-abstention evidence")
        elif q.get("execution_mode") != "provider":
            raise ValueError("Invalid provider execution evidence")
    with (new / "release_review.csv").open(encoding="utf-8-sig", newline="") as fp:
        rows = list(csv.DictReader(fp))
    if len(rows) != len(expected) or {row["id"] for row in rows} != set(expected):
        raise ValueError("Manual review identities differ")
    checks = []
    for row in rows:
        q = originals[row["id"]]
        if any(row[k] != csv_safe(q[k]) for k in ("question", "reference", "answer")) or row["cited_evidence"] != csv_safe(json.dumps(q["cited"], ensure_ascii=False)):
            raise ValueError("Manual review content changed")
        marks = [row[k] for k in ("relevant_0_or_1", "grounded_0_or_1", "citations_0_or_1")]
        if any(mark not in {"0", "1"} for mark in marks):
            raise ValueError("Fill every grade with 0 or 1")
        checks.append(all(mark == "1" for mark in marks))
    summary = {"regression_run": regression["run_id"], "context_policy": CONTEXT_POLICY_VERSION,
               "review_sha256": digest(raw), "reviewed_rows": len(rows),
               "original_quality_pass": True, "probe_quality_pass": all(checks),
               "quality_pass": all(checks)}
    write_json(new / "release_review_summary.json", summary)
    print(json.dumps(summary, indent=2))
    if not summary["quality_pass"]:
        raise SystemExit("[FAIL] Probe manual quality gate failed")
    print("[PASS] Original quality gate and eight fresh manual/proxy checks passed. Other release gates remain separate.")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("audit")
    sub.add_parser("cases")
    cache = sub.add_parser("cache")
    cache.add_argument("--manifest", required=True)
    probe = sub.add_parser("quality")
    probe.add_argument("--manifest", required=True)
    probe.add_argument("--out", required=True)
    probe.add_argument("--pause-seconds", type=int, default=8)
    rv = sub.add_parser("review-release")
    rv.add_argument("--regression-run", required=True)
    rv.add_argument("--probe-run", required=True)
    args = parser.parse_args()
    if args.command == "audit":
        audit()
    elif args.command == "cases":
        print("[PASS]", len(case_data()), "new questions and references validated against unchanged corpus")
    elif args.command == "cache":
        cache_smoke(args)
    elif args.command == "quality":
        quality(args)
    else:
        release_review(args)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Do not dump provider, Redis or configuration exception strings.
        raise SystemExit("[FAIL] Verification stopped: " + type(exc).__name__) from None
